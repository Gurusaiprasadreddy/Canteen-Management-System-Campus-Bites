import React, { useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import api from '@/utils/api';
import ProtectedRoute from "@/components/ProtectedRoute";
import "@/App.css";

// Import pages
import Landing from "@/pages/Landing";
import SmartLogin from "@/pages/auth/SmartLogin";
import SmartSignup from "@/pages/auth/SmartSignup";
import MenuItemPage from "@/pages/forms/MenuItemPage";
import ProteinGoalPage from "@/pages/forms/ProteinGoalPage";
import OrderPage from "@/pages/forms/OrderPage";
import FormsIndex from "@/pages/forms/FormsIndex";
import StudentMasterPage from "@/pages/forms/StudentMasterPage";
import CanteenMasterPage from "@/pages/forms/CanteenMasterPage";
import WellnessQueryPage from "@/pages/forms/WellnessQueryPage";
import RecommendationLogPage from "@/pages/forms/RecommendationLogPage";
import RecommendationFeedbackPage from "@/pages/forms/RecommendationFeedbackPage";

// My Module Forms
import ManagementAccountPage from "@/pages/forms/ManagementAccountPage";
import CrewMemberPage from "@/pages/forms/CrewMemberPage";
import UserAccountPage from "@/pages/forms/UserAccountPage";
import CrewOrderAssignmentPage from "@/pages/forms/CrewOrderAssignmentPage";
import SpendingBudgetPage from "@/pages/forms/SpendingBudgetPage";
import SpendingReportPage from "@/pages/forms/SpendingReportPage";
import UserActivityLogPage from "@/pages/forms/UserActivityLogPage";

// Student
import StudentDashboard from "@/pages/student/Dashboard";
import CanteenView from "@/pages/student/CanteenView";
import Cart from "@/pages/student/Cart";
import OrderTracking from "@/pages/student/OrderTracking";
import OrderHistory from "@/pages/student/OrderHistory";
import SpendingAnalytics from "@/pages/student/SpendingAnalytics";
import AIRecommendations from "@/pages/student/AIRecommendations";

// Crew
import CrewDashboard from "@/pages/crew/Dashboard";

// Management
import ManagementDashboard from "@/pages/management/Dashboard";
import MenuManagement from "@/pages/management/MenuManagement";

function App() {
  // Keep-alive ping to prevent Render backend from spinning down
  useEffect(() => {
    const pingInterval = setInterval(() => {
      api.get('/health').catch(err => console.log('Keep-alive ping failed:', err));
    }, 10000); // 10 seconds

    return () => clearInterval(pingInterval);
  }, []);

  return (
    <div className="App">
      <BrowserRouter>
        <Routes>
          {/* Landing Page */}
          <Route path="/" element={<Landing />} />

          {/* Master Auth Section */}
          <Route path="/login" element={<SmartLogin />} />
          <Route path="/signup" element={<SmartSignup />} />

          {/* Legacy Resets */}
          <Route path="/student/login" element={<Navigate to="/login?tab=student" replace />} />
          <Route path="/crew/login" element={<Navigate to="/login?tab=crew" replace />} />
          <Route path="/management/login" element={<Navigate to="/login?tab=management" replace />} />

          <Route path="/student/register" element={<Navigate to="/signup?tab=student" replace />} />
          <Route path="/crew/signup" element={<Navigate to="/signup?tab=crew" replace />} />
          <Route path="/management/signup" element={<Navigate to="/signup?tab=management" replace />} />

          {/* Student Routes */}
          <Route element={<ProtectedRoute role="student" />}>
            <Route path="/student/dashboard" element={<StudentDashboard />} />
            <Route path="/student/canteen/:canteenId" element={<CanteenView />} />
            <Route path="/student/cart" element={<Cart />} />
            <Route path="/student/checkout" element={<Navigate to="/student/cart" replace />} />
            <Route path="/student/orders/tracking" element={<OrderTracking />} />
            <Route path="/student/orders/history" element={<OrderHistory />} />
            <Route path="/student/spending" element={<SpendingAnalytics />} />
            <Route path="/student/ai-recommendations" element={<AIRecommendations />} />
            <Route path="/student/nutrition-goal" element={<ProteinGoalPage />} />
          </Route>

          {/* Crew Routes */}
          <Route element={<ProtectedRoute role="crew" />}>
            <Route path="/crew/dashboard" element={<CrewDashboard />} />
          </Route>

          {/* Management Routes */}
          <Route element={<ProtectedRoute role="management" />}>
            <Route path="/management/dashboard" element={<ManagementDashboard />} />
            <Route path="/management/menu" element={<MenuManagement />} />
            <Route path="/management/menu/add" element={<Navigate to="/management/menu" replace />} />
          </Route>

          {/* Assignment Forms */}
          <Route element={<ProtectedRoute />}>
            <Route path="/forms" element={<FormsIndex />} />
            <Route path="/forms/menu-items" element={<MenuItemPage />} />
            <Route path="/forms/students" element={<StudentMasterPage />} />
            <Route path="/forms/canteens" element={<CanteenMasterPage />} />
            <Route path="/forms/orders" element={<OrderPage />} />
            <Route path="/forms/wellness-queries" element={<WellnessQueryPage />} />
            <Route path="/forms/recommendation-logs" element={<RecommendationLogPage />} />
            <Route path="/forms/recommendation-feedback" element={<RecommendationFeedbackPage />} />

            {/* My Module Forms */}
            <Route path="/forms/management-accounts" element={<ManagementAccountPage />} />
            <Route path="/forms/crew-members" element={<CrewMemberPage />} />
            <Route path="/forms/user-accounts" element={<UserAccountPage />} />
            <Route path="/forms/crew-order-assignments" element={<CrewOrderAssignmentPage />} />
            <Route path="/forms/spending-budgets" element={<SpendingBudgetPage />} />
            <Route path="/forms/spending-reports" element={<SpendingReportPage />} />
            <Route path="/forms/user-activity-logs" element={<UserActivityLogPage />} />
          </Route>

          {/* Fallback */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
      <Toaster position="top-right" expand={true} richColors />
    </div>
  );
}

export default App;
