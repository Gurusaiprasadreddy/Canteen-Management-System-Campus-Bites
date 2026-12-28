import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2, Plus, RotateCcw, Send, Sparkles } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import api, { getErrorMessage } from '@/utils/api';
import { getAuth } from '@/utils/auth';
import { addToCartWithConfirm, getCartItemCount } from '@/utils/cart';
import { getImageUrl } from '@/utils/config';
import { toast } from 'sonner';

const WELCOME = {
  role: 'assistant',
  content: "Hi! I'm your canteen nutritionist. Tell me how you're feeling or what you'd like to eat, and I'll suggest dishes from today's menu.",
};

const QUICK_CHIPS = [
  { label: '🤕 Headache', text: 'I have a headache' },
  { label: '😰 Stressed', text: 'I am feeling stressed' },
  { label: '⚡ Low Energy', text: 'I feel tired and low energy' },
  { label: '🏋️ Post-Workout', text: 'I just finished a gym workout' },
  { label: '🤧 Cold/Flu', text: 'I have a cold' },
  { label: '💪 High Protein', text: 'High protein food' },
  { label: '💰 Under ₹50', text: 'Something under ₹50' },
];

const loadChat = (key) => {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key));
    return Array.isArray(saved) && saved.length > 0 ? saved : [WELCOME];
  } catch {
    return [WELCOME];
  }
};

function DishCard({ dish, onAdd, onOpen }) {
  return (
    <div className="bg-white rounded-xl border border-gray-200 p-2 flex items-center gap-2 min-w-0" data-testid="chat-dish">
      <button type="button" onClick={onOpen} className="flex items-center gap-3 flex-1 min-w-0 text-left">
        {dish.image_url && (
          <img src={getImageUrl(dish.image_url)} alt="" loading="lazy" className="w-14 h-14 rounded-lg object-cover shrink-0" />
        )}
        <span className="min-w-0">
          <span className="block font-semibold text-sm text-gray-900 truncate">
            <span className={`inline-block w-2 h-2 rounded-full mr-1.5 ${dish.veg_type === 'veg' ? 'bg-green-600' : 'bg-red-600'}`} title={dish.veg_type} />
            {dish.name}
          </span>
          <span className="block text-xs text-gray-500">
            {dish.nutrition?.calories} kcal · {dish.nutrition?.protein}g protein
          </span>
          <span className="block text-xs">
            <span className="font-bold text-orange-600">₹{dish.price}</span>
            <span className="text-gray-500"> · {dish.canteen_name}</span>
          </span>
        </span>
      </button>
      <Button size="sm" onClick={onAdd} aria-label={`Add ${dish.name} to cart`} className="rounded-full bg-orange-600 hover:bg-orange-700 text-white shrink-0">
        <Plus className="w-4 h-4 mr-1" /> Add
      </Button>
    </div>
  );
}

export default function NutritionistChat() {
  const navigate = useNavigate();
  const storageKey = `nutritionist_chat_${getAuth().user?.user_id}`;
  const [messages, setMessages] = useState(() => loadChat(storageKey));
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [cartCount, setCartCount] = useState(getCartItemCount());
  const listRef = useRef(null);
  const chatId = useRef(0); // Changes on "New chat", so a late reply is not added to it

  useEffect(() => {
    sessionStorage.setItem(storageKey, JSON.stringify(messages.slice(-50)));
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages, loading, storageKey]);

  const send = async (value) => {
    const text = value.trim();
    if (loading) return;
    if (!text) {
      toast.error('Please type a message first');
      return;
    }

    const history = messages.filter((m) => m !== WELCOME).slice(-12).map((m) => ({
      role: m.role,
      content: m.content.slice(0, 2000),
      item_ids: (m.dishes || []).map((d) => d.item_id),
    }));
    const currentChat = chatId.current;
    setMessages((prev) => [...prev, { role: 'user', content: text }]);
    setInput('');
    setLoading(true);

    try {
      const { data } = await api.post('/ai/recommendations/symptom', { symptom: text, history });
      if (currentChat !== chatId.current) return;
      setMessages((prev) => [...prev, {
        role: 'assistant',
        content: data.explanation,
        dishes: data.recommended_items,
        avoid: data.avoid,
        suggestions: data.suggestions,
      }]);
    } catch (error) {
      if (currentChat !== chatId.current) return;
      toast.error(getErrorMessage(error, 'The nutritionist is unavailable. Please try again.'));
      setMessages((prev) => prev.slice(0, -1));
      setInput(text); // Lets the student retry without typing again
    } finally {
      if (currentChat === chatId.current) setLoading(false);
    }
  };

  const startNewChat = () => {
    chatId.current += 1;
    setMessages([WELCOME]);
    setInput('');
    setLoading(false);
  };

  const addDish = (dish) => {
    if (!addToCartWithConfirm(dish)) return;
    setCartCount(getCartItemCount());
    toast.success(`${dish.name} added to cart!`);
  };

  const last = messages[messages.length - 1];
  const chips = last.suggestions?.length > 0 ? last.suggestions.map((s) => ({ label: s, text: s })) : QUICK_CHIPS;

  return (
    <div className="bg-white rounded-3xl p-4 sm:p-6 shadow-lg border border-orange-100 h-[75vh] flex flex-col">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
        <h2 className="text-xl sm:text-2xl font-bold flex items-center gap-2">
          <Sparkles className="w-6 h-6 text-orange-600" />
          Chat with AI Nutritionist
        </h2>
        <div className="flex gap-2">
          {cartCount > 0 && (
            <Button size="sm" variant="outline" onClick={() => navigate('/student/cart')} data-testid="chat-cart">
              View cart ({cartCount})
            </Button>
          )}
          {messages.length > 1 && (
            <Button size="sm" variant="ghost" onClick={startNewChat} data-testid="new-chat">
              <RotateCcw className="w-4 h-4 mr-1" /> New chat
            </Button>
          )}
        </div>
      </div>

      <div ref={listRef} className="flex-1 overflow-y-auto p-2 sm:p-4 space-y-4" aria-live="polite" data-testid="chat-messages">
        {messages.map((msg, idx) => (
          <div key={idx} className={`flex ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
            <div className={`max-w-[90%] sm:max-w-[80%] rounded-2xl p-4 ${msg.role === 'user' ? 'bg-gradient-to-r from-orange-500 to-amber-500 text-white rounded-br-none' : 'bg-gray-100 text-gray-800 rounded-bl-none'}`}>
              <p className="whitespace-pre-line break-words">{msg.content}</p>
              {msg.dishes?.length > 0 && (
                <div className="mt-3 grid grid-cols-1 gap-2 md:grid-cols-2">
                  {msg.dishes.map((dish) => (
                    <DishCard
                      key={dish.item_id}
                      dish={dish}
                      onAdd={() => addDish(dish)}
                      onOpen={() => navigate(`/student/canteen/${dish.canteen_id}#${dish.item_id}`)}
                    />
                  ))}
                </div>
              )}
              {msg.avoid?.length > 0 && (
                <p className="mt-3 text-sm"><span className="font-bold">Better to avoid:</span> {msg.avoid.join(', ')}</p>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex justify-start">
            <div className="bg-gray-100 rounded-2xl p-4 rounded-bl-none flex items-center gap-2">
              <Loader2 className="w-4 h-4 animate-spin text-gray-400" />
              <span className="text-gray-500 text-sm">Thinking...</span>
            </div>
          </div>
        )}
      </div>

      <div className="pt-4 border-t border-gray-100">
        <div className="flex gap-2 mb-3 overflow-x-auto pb-2">
          {chips.map((chip) => (
            <button
              key={chip.label}
              type="button"
              disabled={loading}
              onClick={() => send(chip.text)}
              className="whitespace-nowrap bg-gray-50 hover:bg-orange-100 text-gray-700 px-3 py-1 rounded-full text-xs font-medium border border-gray-200 disabled:opacity-50"
            >
              {chip.label}
            </button>
          ))}
        </div>
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); send(input); }}>
          <Input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            maxLength={500}
            aria-label="Message the nutritionist"
            placeholder="Try 'veg lunch under 100' or 'calories in masala dosa'"
            className="rounded-xl border-gray-200 focus:ring-orange-500"
          />
          <Button type="submit" aria-label="Send" className="rounded-xl bg-orange-600 hover:bg-orange-700 text-white" disabled={loading}>
            <Send className="w-4 h-4" />
          </Button>
        </form>
        <p className="text-[11px] text-gray-400 mt-2">General food suggestions, not medical advice.</p>
      </div>
    </div>
  );
}
