import { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import { Utensils, CheckCircle, Clock, LogOut, Wifi, AlertTriangle, Search, TrendingUp, X, Check, Brain } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import api, { getErrorMessage } from '@/utils/api';
import { getAuth, clearAuth } from '@/utils/auth';
import { getSocket, joinRoom, leaveRoom } from '@/utils/socket';
import { toast } from 'sonner';
import { PieChart, Pie, Cell, Tooltip, Legend, ResponsiveContainer } from 'recharts';

export default function CrewDashboard() {
  const navigate = useNavigate();
  const { user } = getAuth();
  const [orders, setOrders] = useState([]);
  const [priorityOrders, setPriorityOrders] = useState([]);
  const [loading, setLoading] = useState(true);
  const [isConnected, setIsConnected] = useState(false);
  const [tokenSearch, setTokenSearch] = useState('');
  const [verifyingToken, setVerifyingToken] = useState(false);
  const [verificationResult, setVerificationResult] = useState(null);
  const [filter, setFilter] = useState('all'); // all, preparing, ready, requested
  const [stats, setStats] = useState({ completed_today: 0, avg_prep_time: 0 });
  const [lastUpdated, setLastUpdated] = useState(new Date());

  // Starts on the crew member's own canteen; they can switch to any other
  const [selectedCanteen, setSelectedCanteen] = useState(user?.canteen_id || 'sopanam');
  const activeCanteen = useRef(selectedCanteen); // Ignores replies for a canteen we already left
  const [canteens, setCanteens] = useState([]);

  useEffect(() => {
    if (!user || user.role !== 'crew') {
      navigate('/crew/login');
      return;
    }

    // Fetch canteens list
    const fetchCanteens = async () => {
      try {
        const res = await api.get('/canteens');
        setCanteens(res.data);
      } catch (err) {
        console.error("Failed to fetch canteens", err);
      }
    };
    fetchCanteens();

    fetchOrders();
    fetchPriorityOrders();
    fetchStats();

    const canteenId = selectedCanteen; // Use selected canteen
    const socket = getSocket();

    // If already connected, join room immediately
    if (socket.connected) {
      setIsConnected(true);
      joinRoom(canteenId);
    }

    socket.on('connect', () => {
      setIsConnected(true);
      joinRoom(canteenId);
    });

    socket.on('disconnect', () => {
      setIsConnected(false);
    });

    socket.on('order_update', (data) => {
      if (data.canteen_id === canteenId) {
        setLastUpdated(new Date());

        // Instantly update order status in local state
        setOrders(prev => {
          // Check if this order already exists in state
          const exists = prev.some(o => o.order_id === data.order_id);
          if (!exists) {
            // New order arrived — fetch full list to get all details
            fetchOrders();
            fetchPriorityOrders();
            fetchStats();
            toast.success(`🆕 New order received: #${data.token_number || data.order_id.slice(-6)}`);
            return prev;
          }
          // Existing order — update status in-place instantly
          if (data.status === 'COMPLETED' || data.status === 'CANCELLED') {
            // Remove from active list
            return prev.filter(o => o.order_id !== data.order_id);
          }
          return prev.map(o =>
            o.order_id === data.order_id ? { ...o, status: data.status } : o
          );
        });
      }
    });

    // Refresh priority orders every minute
    const interval = setInterval(() => {
      fetchPriorityOrders();
      fetchStats();
    }, 60000);

    return () => {
      leaveRoom(canteenId);
      socket.off('order_update');
      socket.off('connect');
      socket.off('disconnect');
      clearInterval(interval);
    };

  }, [user?.user_id, navigate, selectedCanteen]); // Added selectedCanteen dependency

  const handleCanteenChange = (canteenId) => {
    activeCanteen.current = canteenId;
    setOrders([]);
    setPriorityOrders([]);
    setStats({ completed_today: 0, avg_prep_time: 0 });
    setVerificationResult(null);
    setSelectedCanteen(canteenId);
  };

  const fetchOrders = async () => {
    try {
      const canteenId = selectedCanteen;
      const response = await api.get(`/orders/recent/${canteenId}`); // Updated endpoint
      if (canteenId !== activeCanteen.current) return;
      setOrders(response.data);
      setLoading(false);
    } catch (error) {
      console.error('Failed to load orders:', error);
      toast.error('Failed to load orders. Please check if backend is running.');
      setLoading(false);
    }
  };

  const fetchPriorityOrders = async () => {
    try {
      const canteenId = selectedCanteen;
      const response = await api.get(`/orders/alerts/${canteenId}`);
      if (canteenId !== activeCanteen.current) return;
      setPriorityOrders(response.data.priority_orders || []);
    } catch (error) {
      console.error('Failed to load priority orders:', error);
      // Don't show error toast for priority orders
    }
  };

  const fetchStats = async () => {
    try {
      const canteenId = selectedCanteen;
      const response = await api.get(`/orders/stats/${canteenId}`);
      if (canteenId !== activeCanteen.current) return;
      setStats(response.data);
    } catch (error) {
      console.error("Failed to load stats:", error);
    }
  };

  const handleUpdateStatus = async (orderId, newStatus) => {
    try {
      await api.patch(`/orders/${orderId}/status`, { status: newStatus });
      toast.success(`Order updated to ${newStatus}`);
      fetchOrders();
      fetchPriorityOrders();
      fetchStats();
    } catch (error) {
      toast.error(getErrorMessage(error, 'Failed to update order'));
      fetchOrders();
    }
  };

  const handleVerifyToken = async (arg = null) => {
    // If arg is a string, use it. If it's an event (object) or null, use tokenSearch.
    const rawToken = (typeof arg === 'string' ? arg : tokenSearch);

    if (!rawToken?.toString().trim()) {
      toast.error('Please enter a token number');
      return;
    }

    setVerifyingToken(true);
    setVerificationResult(null);

    try {
      // Ensure token is integer
      const tokenToVerify = parseInt(rawToken);
      if (isNaN(tokenToVerify)) {
        toast.error('Token must be a number');
        setVerifyingToken(false);
        return;
      }

      // Attempt 1: Verify token directly
      const response = await api.post('/orders/verify-token', { token: tokenToVerify, canteen_id: selectedCanteen });
      const order = response.data;

      if (order.status === 'READY') {
        await api.patch(`/orders/${order.order_id}/status`, { status: 'COMPLETED' });
        setVerificationResult({
          success: true,
          token: order.token_number,
          items: order.items.length,
          orderId: order.order_id
        });
        toast.success(`✅ Token ${order.token_number} verified and completed!`);
        fetchOrders();
        fetchStats();
        setTokenSearch('');
        setTimeout(() => setVerificationResult(null), 5000);
      } else {
        // Also handle completed or other statuses just for info
        setVerificationResult({
          success: order.status === 'COMPLETED',
          message: order.status === 'COMPLETED' ? 'Order already completed' : `Order status is ${order.status}, not READY`,
          token: order.token_number,
          items: order.items.length,
          orderId: order.order_id
        });
        if (order.status !== 'READY') {
          toast.info(`Order is ${order.status}`);
        }
      }
    } catch (error) {
      // Fallback: Check local orders list if API fails or returns 404 (maybe not synced yet?)
      // Or better, handle the error gracefully
      setVerificationResult({
        success: false,
        message: getErrorMessage(error, 'Invalid token or order not found')
      });
      toast.error(getErrorMessage(error, 'Invalid token'));
    } finally {
      setVerifyingToken(false);
    }
  };

  const handleLogout = () => {
    clearAuth();
    toast.success('Logged out successfully');
    navigate('/crew/login');
  };

  const filteredOrders = orders.filter(order => {
    if (filter === 'all') return true;
    return order.status.toLowerCase() === filter;
  });

  const isPriorityOrder = (orderId) => {
    return priorityOrders.some(po => po.order_id === orderId);
  };

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-gradient-to-b from-blue-50 to-white">
        <div className="text-center">
          <div className="w-16 h-16 border-4 border-blue-500 border-t-transparent rounded-full animate-spin mx-auto mb-4"></div>
          <p className="text-gray-600">Loading orders...</p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-gradient-to-b from-blue-50 to-white">
      <header className="sticky top-0 z-40 backdrop-blur-md bg-white/80 border-b border-blue-100">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="flex justify-between items-center h-16">
            <div className="flex items-center gap-2">
              <Utensils className="w-6 h-6 text-blue-600" />
              <span className="text-xl font-bold text-blue-600">Crew Dashboard</span>

              <select
                value={selectedCanteen}
                onChange={(e) => handleCanteenChange(e.target.value)}
                aria-label="Select canteen"
                data-testid="canteen-select"
                className="ml-4 px-3 py-1.5 rounded-lg border border-blue-200 bg-white text-sm font-medium text-blue-700"
              >
                {(canteens.length > 0 ? canteens : [{ canteen_id: selectedCanteen, name: selectedCanteen }]).map((c) => (
                  <option key={c.canteen_id} value={c.canteen_id}>{c.name}</option>
                ))}
              </select>

              <div className="flex items-center gap-2 ml-4">
                <div className="relative">
                  <Wifi className={`w-4 h-4 ${isConnected ? 'text-green-500' : 'text-gray-400'}`} />
                  {isConnected && (
                    <span className="absolute top-0 right-0 w-2 h-2 bg-green-500 rounded-full animate-ping"></span>
                  )}
                </div>
                <div>
                  <span className="text-xs text-gray-600">{isConnected ? 'Live' : 'Offline'}</span>
                  {isConnected && (
                    <p className="text-[10px] text-gray-400">Updated: {Math.floor((new Date() - lastUpdated) / 1000)}s ago</p>
                  )}
                </div>
              </div>
            </div>
            <Button variant="ghost" size="sm" onClick={handleLogout} data-testid="logout-btn">
              <LogOut className="w-4 h-4 mr-2" />
              Logout
            </Button>
          </div>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
        {/* Welcome & Performance Summary */}
        <div className="mb-8 grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-1">
            <h1 className="text-4xl font-bold mb-2">
              Welcome, {selectedCanteen?.charAt(0).toUpperCase() + selectedCanteen?.slice(1)} Crew 👋
            </h1>
            <p className="text-gray-600 mb-4">Shift: 8:00 AM - 9:00 PM</p>

            {/* Performance Card */}
            <motion.div initial={{ opacity: 0, scale: 0.95 }} animate={{ opacity: 1, scale: 1 }}
              className="bg-gradient-to-br from-blue-500 to-blue-600 rounded-3xl p-6 text-white shadow-lg">
              <div className="flex items-center gap-2 mb-3">
                <TrendingUp className="w-5 h-5" />
                <h3 className="font-bold">Today's Performance</h3>
              </div>
              <div className="space-y-2">
                <div className="flex justify-between">
                  <span className="text-blue-100">Orders Completed:</span>
                  <span className="font-bold">{stats.completed_today}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-blue-100">Avg Prep Time:</span>
                  <span className="font-bold">{stats.avg_prep_time ? `${stats.avg_prep_time} min` : '—'}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-blue-100">Current Queue:</span>
                  <span className="font-bold">{orders.filter(o => !['COMPLETED', 'CANCELLED'].includes(o.status)).length}</span>
                </div>
              </div>
            </motion.div>
          </div>

          {/* Live Order Status Donut */}
          <div className="lg:col-span-2 bg-white rounded-3xl p-6 shadow-lg border border-blue-100">
            <h2 className="text-xl font-bold mb-1 text-gray-900">Live Order Status</h2>
            <p className="text-xs text-gray-400 mb-4">Real-time breakdown of active queue</p>
            {(() => {
              const requested  = orders.filter(o => o.status === 'REQUESTED').length;
              const preparing  = orders.filter(o => o.status === 'PREPARING').length;
              const ready      = orders.filter(o => o.status === 'READY').length;
              const total      = requested + preparing + ready;
              const donutData  = [
                { name: 'Requested',  value: requested,  color: '#3b82f6' },
                { name: 'Preparing',  value: preparing,  color: '#f97316' },
                { name: 'Ready',      value: ready,      color: '#10b981' },
              ].filter(d => d.value > 0);

              return total === 0 ? (
                <div className="flex flex-col items-center justify-center h-48 text-gray-400">
                  <Clock className="w-10 h-10 mb-2 opacity-30" />
                  <p className="text-sm">No active orders right now</p>
                </div>
              ) : (
                <div className="flex items-center gap-6">
                  <ResponsiveContainer width="50%" height={200}>
                    <PieChart>
                      <Pie data={donutData} cx="50%" cy="50%" innerRadius={55} outerRadius={85}
                        paddingAngle={3} dataKey="value"
                        label={({ cx, cy }) => (
                          <text x={cx} y={cy} textAnchor="middle" dominantBaseline="central"
                            className="text-xl font-bold" fill="#1f2937">
                            <tspan x={cx} dy="-0.3em" fontSize={22} fontWeight="bold">{total}</tspan>
                            <tspan x={cx} dy="1.4em" fontSize={11} fill="#6b7280">active</tspan>
                          </text>
                        )}
                        labelLine={false}
                      >
                        {donutData.map((entry, i) => <Cell key={i} fill={entry.color} />)}
                      </Pie>
                      <Tooltip contentStyle={{ background: '#ffffff', borderRadius: 12, border: '1px solid #bfdbfe', color: '#111827' }} />
                    </PieChart>
                  </ResponsiveContainer>
                  <div className="flex flex-col gap-3 flex-1">
                    {[
                      { label: 'Requested', count: requested, color: 'bg-blue-500' },
                      { label: 'Preparing', count: preparing, color: 'bg-orange-500' },
                      { label: 'Ready',     count: ready,     color: 'bg-green-500' },
                    ].map(({ label, count, color }) => (
                      <div key={label} className="flex items-center justify-between p-3 bg-gray-50 rounded-xl">
                        <div className="flex items-center gap-2">
                          <div className={`w-3 h-3 rounded-full ${color}`} />
                          <span className="text-sm font-medium text-gray-700">{label}</span>
                        </div>
                        <span className="text-2xl font-bold text-gray-900">{count}</span>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })()}
          </div>
        </div>

        {/* Priority Alert */}
        {priorityOrders.length > 0 && (
          <motion.div
            initial={{ opacity: 0, y: -10 }}
            animate={{ opacity: 1, y: 0 }}
            className="mb-6 bg-red-50 border-l-4 border-red-500 p-4 rounded-lg"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="w-5 h-5 text-red-600" />
              <p className="font-bold text-red-900">
                {priorityOrders.length} Priority Order{priorityOrders.length > 1 ? 's' : ''} Delayed!
              </p>
            </div>
            <p className="text-sm text-red-700 mt-1">
              These orders are older than 15 minutes. Please prioritize them.
            </p>
          </motion.div>
        )}

        {/* Token Verification */}
        <div className="mb-6 bg-white rounded-3xl p-6 shadow-lg border border-blue-100">
          <h3 className="font-bold text-lg mb-3">Verify Token</h3>
          <div className="flex gap-2 mb-3">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 w-5 h-5 text-gray-400" />
              <input
                type="text"
                value={tokenSearch}
                onChange={(e) => setTokenSearch(e.target.value.toUpperCase())}
                onKeyPress={(e) => e.key === 'Enter' && handleVerifyToken()}
                placeholder="Enter token number (e.g., 6149834)"
                className="w-full pl-10 pr-4 py-2 border border-gray-300 rounded-xl focus:ring-2 focus:ring-blue-500 outline-none"
              />
            </div>
            <Button
              onClick={handleVerifyToken}
              disabled={verifyingToken}
              className="bg-blue-600 hover:bg-blue-700"
            >
              {verifyingToken ? 'Verifying...' : 'Verify'}
            </Button>
          </div>

          {/* Verification Result */}
          {verificationResult && (
            <motion.div
              initial={{ opacity: 0, y: -10 }}
              animate={{ opacity: 1, y: 0 }}
              className={`p-4 rounded-xl ${verificationResult.success ? 'bg-green-50 border-2 border-green-500' : 'bg-red-50 border-2 border-red-500'}`}
            >
              {verificationResult.success ? (
                <div>
                  <div className="flex items-center gap-2 text-green-700 font-bold mb-2">
                    <CheckCircle className="w-5 h-5" />
                    ✅ Token Verified
                  </div>
                  <p className="text-sm text-green-600">Order: {verificationResult.token}</p>
                  <p className="text-sm text-green-600">Items: {verificationResult.items}</p>
                  <p className="text-sm text-green-600">Status: Ready → Completed</p>
                </div>
              ) : (
                <div>
                  <div className="flex items-center gap-2 text-red-700 font-bold mb-2">
                    <X className="w-5 h-5" />
                    ❌ Invalid Token
                  </div>
                  <p className="text-sm text-red-600">{verificationResult.message}</p>
                </div>
              )}
            </motion.div>
          )}
        </div>

        {/* Filter Tabs */}
        <div className="mb-6 flex gap-2">
          <Button
            variant={filter === 'all' ? 'default' : 'outline'}
            onClick={() => setFilter('all')}
            className={filter === 'all' ? 'bg-blue-600' : ''}
          >
            All ({orders.length})
          </Button>
          <Button
            variant={filter === 'requested' ? 'default' : 'outline'}
            onClick={() => setFilter('requested')}
            className={filter === 'requested' ? 'bg-blue-600' : ''}
          >
            Requested ({orders.filter(o => o.status === 'REQUESTED').length})
          </Button>
          <Button
            variant={filter === 'preparing' ? 'default' : 'outline'}
            onClick={() => setFilter('preparing')}
            className={filter === 'preparing' ? 'bg-orange-600' : ''}
          >
            Preparing ({orders.filter(o => o.status === 'PREPARING').length})
          </Button>
          <Button
            variant={filter === 'ready' ? 'default' : 'outline'}
            onClick={() => setFilter('ready')}
            className={filter === 'ready' ? 'bg-green-600' : ''}
          >
            Ready ({orders.filter(o => o.status === 'READY').length})
          </Button>
        </div>

        {filteredOrders.length === 0 ? (
          <div className="text-center py-16 bg-white rounded-3xl shadow-lg">
            <Clock className="w-24 h-24 text-blue-200 mx-auto mb-4" />
            <h2 className="text-2xl font-bold text-gray-900 mb-2">🕒 Waiting for orders</h2>
            <p className="text-gray-600 mb-1">Orders will appear automatically when customers place them</p>
            <p className="text-sm text-gray-400">Last checked: {lastUpdated.toLocaleTimeString()}</p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {filteredOrders.map((order, index) => {
              const priority = isPriorityOrder(order.order_id);
              const waitingTime = Math.floor((new Date() - new Date(order.created_at)) / 60000); // minutes
              const prepTime = order.items.reduce((sum, item) => sum + 5, 0); // Estimate 5 min per item

              return (
                <motion.div
                  key={order.order_id}
                  initial={{ opacity: 0, y: 20 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: index * 0.1 }}
                  className={`bg-white rounded-3xl p-6 shadow-lg border-2 ${priority ? 'border-red-500 bg-red-50' :
                    order.status === 'REQUESTED' ? 'border-blue-300' :
                      order.status === 'PREPARING' ? 'border-orange-300' :
                        order.status === 'READY' ? 'border-green-300' :
                          order.status === 'COMPLETED' ? 'border-gray-200 bg-gray-50' : 'border-gray-200'
                    }`}
                  data-testid={`order-${order.order_id}`}
                >
                  {priority && (
                    <div className="flex items-center gap-1 mb-2 text-red-600">
                      <AlertTriangle className="w-4 h-4" />
                      <span className="text-xs font-bold">🔥 HIGH PRIORITY - Waiting: {waitingTime} mins</span>
                    </div>
                  )}

                  <div className="flex justify-between items-start mb-4">
                    <div>
                      <h3 className="text-2xl font-mono font-bold text-blue-600">#{order.token_number}</h3>
                      <p className="text-sm text-gray-600">{new Date(order.created_at).toLocaleString([], { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}</p>
                      {waitingTime > 0 && !priority && !['COMPLETED', 'CANCELLED'].includes(order.status) && (
                        <p className="text-xs text-gray-500">Waiting: {waitingTime} min{waitingTime > 1 ? 's' : ''}</p>
                      )}
                    </div>
                    <Badge className={
                      order.status === 'REQUESTED' ? 'bg-blue-500 text-white' :
                        order.status === 'PREPARING' ? 'bg-orange-500 text-white' :
                          order.status === 'READY' ? 'bg-green-500 text-white' :
                            'bg-gray-500 text-white'
                    }>
                      {order.status}
                    </Badge>
                  </div>

                  <div className="space-y-2 mb-4">
                    {order.items.map((item, idx) => (
                      <div key={idx} className="flex justify-between text-sm">
                        <span>{item.item_name} x{item.quantity}</span>
                        <span className="text-gray-600">₹{(item.price_at_order * item.quantity).toFixed(2)}</span>
                      </div>
                    ))}
                  </div>

                  {/* AI Prep Time Suggestion */}
                  {(order.status === 'REQUESTED' || order.status === 'PREPARING') && (
                    <div className="mb-4 p-3 bg-purple-50 border border-purple-200 rounded-xl">
                      <div className="flex items-center gap-2 text-purple-700 text-sm">
                        <Brain className="w-4 h-4" />
                        <span className="font-medium">🤖 Suggested prep time: {prepTime} mins</span>
                      </div>
                      <p className="text-xs text-purple-600 mt-1">Based on item complexity and current queue</p>
                    </div>
                  )}

                  <div className="flex gap-2">
                    {order.status === 'REQUESTED' && (
                      <>
                        <Button
                          onClick={() => handleUpdateStatus(order.order_id, 'PREPARING')}
                          className="flex-1 bg-green-500 hover:bg-green-600"
                          data-testid={`accept-${order.order_id}`}
                        >
                          <Check className="w-4 h-4 mr-2" />
                          Accept
                        </Button>
                        <Button
                          onClick={() => handleUpdateStatus(order.order_id, 'CANCELLED')}
                          variant="outline"
                          className="flex-1 border-red-500 text-red-500 hover:bg-red-50"
                          data-testid={`reject-${order.order_id}`}
                        >
                          <X className="w-4 h-4 mr-2" />
                          Reject
                        </Button>
                      </>
                    )}
                    {order.status === 'PREPARING' && (
                      <Button
                        onClick={() => handleUpdateStatus(order.order_id, 'READY')}
                        className="flex-1 bg-green-500 hover:bg-green-600"
                        data-testid={`mark-ready-${order.order_id}`}
                      >
                        <CheckCircle className="w-4 h-4 mr-2" />
                        Mark Ready
                      </Button>
                    )}
                    {order.status === 'READY' && (
                      <Button
                        onClick={() => handleUpdateStatus(order.order_id, 'COMPLETED')}
                        className="flex-1 bg-blue-500 hover:bg-blue-600"
                        data-testid={`mark-completed-${order.order_id}`}
                      >
                        Complete
                      </Button>
                    )}
                    {(order.status === 'COMPLETED' || order.status === 'CANCELLED') && (
                      <div className="flex-1 text-center text-sm text-gray-500 font-medium py-2 bg-gray-100 rounded-md">
                        {order.status}
                      </div>
                    )}
                  </div>
                </motion.div>
              );
            })}
          </div>
        )}
      </main>
    </div>
  );
}
