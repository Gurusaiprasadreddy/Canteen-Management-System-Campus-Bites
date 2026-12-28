import asyncio
import json
import logging
import os
import random
import re
from typing import Dict, List

from settings import LOCAL_TZ, env_value, parse_stored_date

try:
    from google import genai
except ImportError:
    genai = None

logger = logging.getLogger(__name__)

GEMINI_API_KEY = env_value('GEMINI_API_KEY')
# "-latest" follows Google's current Flash model, so retired versions don't break the app
GEMINI_MODEL = os.environ.get('GEMINI_MODEL') or 'gemini-flash-latest'
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if genai and GEMINI_API_KEY else None


async def ask_gemini(prompt: str) -> str:
    """Return Gemini's reply, or "" when it is not configured or fails."""
    if not gemini_client:
        return ""
    try:
        response = await asyncio.wait_for(
            gemini_client.aio.models.generate_content(model=GEMINI_MODEL, contents=prompt), timeout=45
        )
        return (response.text or "").strip()
    except Exception as e:
        logger.error(f"Gemini error: {e!r}")
        return ""


DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MEAL_CATEGORIES = {
    "breakfast": ["Breakfast"],
    "lunch": ["Main Course"],
    "dinner": ["Main Course", "Snacks"],
}


def _meal_entry(item: Dict) -> Dict:
    return {
        "item_id": item["item_id"],
        "item_name": item["name"],
        "protein": item.get("nutrition", {}).get("protein", 0),
        "image_url": item.get("image_url"),
        "price": item.get("price"),
        "canteen_id": item.get("canteen_id"),
    }


def build_rule_based_plan(items: List[Dict], daily_goals: Dict) -> Dict:
    """Pick, for each meal, the dishes closest to a third of the daily goals."""
    per_meal = {key: value / 3 for key, value in daily_goals.items()}

    def distance(item):
        nutrition = item.get("nutrition", {})
        return sum(abs(nutrition.get(k, 0) - goal) / goal for k, goal in per_meal.items())

    plan = {day: {} for day in DAYS}
    for offset, (meal, categories) in enumerate(MEAL_CATEGORIES.items()):
        pool = [i for i in items if i.get("category") in categories] or items
        # One entry per dish, because canteens share dish names
        best = list({i["name"]: i for i in sorted(pool, key=distance, reverse=True)}.values())[::-1][:7]
        for index, day in enumerate(DAYS):
            if best:
                plan[day][meal] = _meal_entry(best[(index + offset * 2) % len(best)])
    return plan


class AIService:
    def __init__(self):
        # Pre-defined associations for "Predictive Personalization" (Apriori-style rules)
        # Item Name -> List of complementary Item Names
        self.associations = {
            "Chicken Biryani": ["Coke", "Pepsi", "Ice Cream", "Raita"],
            "Veg Biryani": ["Paneer Butter Masala", "Lime Soda", "Raita"],
            "Masala Dosa": ["Filter Coffee", "Vada"],
            "Idli": ["Vada", "Filter Coffee"],
            "Fried Rice": ["Gobi Manchurian", "Coke"],
            "Meals": ["Omelette", "Fish Fry"],
            "Burger": ["French Fries", "Coke", "Milkshake"]
        }

    async def get_collaborative_recommendations(self, order_history_items: List[Dict], available_items: List[Dict]) -> List[Dict]:
        """
        Predictive Personalization (The Recommender)
        Uses simplified Apriori-style logic/rules to suggest complementary pairings.
        """
        if not order_history_items:
            # Cold start: Recommend popular items
            return [item for item in available_items if item.get("category") in ["Main Course", "Snacks"]][:3]

        last_ordered_names = [item["item_name"] for item in order_history_items[:3]]  # Cart items first, then the newest orders
        
        recommendations = []
        suggested_names = set()
        
        for last_item in last_ordered_names:
            # Check association rules
            for key_item, complements in self.associations.items():
                if key_item.lower() in last_item.lower():
                    # Found a match, add its complements
                    for comp_name in complements:
                        if comp_name not in suggested_names:
                            # Find the actual item object
                            match = next((i for i in available_items if comp_name.lower() in i["name"].lower()), None)
                            if match:
                                recommendations.append(match)
                                suggested_names.add(comp_name)
        
        # If we don't have enough specific recommendations, fill with popular/random items
        if len(recommendations) < 3:
            remaining = [i for i in available_items if i["name"] not in suggested_names]
            random.shuffle(remaining)
            recommendations.extend(remaining[:3-len(recommendations)])
            
        return recommendations[:3]

    async def generate_weekly_diet_plan(self, goal: str, current_weight: float, target_weight: float,
                                        available_items: List[Dict], protein_goal: float = None,
                                        carbs_goal: float = None, calories_goal: float = None) -> Dict:
        """Weekly plan from real menu items: Gemini when available, otherwise rule-based."""
        goals = {
            "protein": protein_goal or 60,
            "carbs": carbs_goal or 250,
            "calories": calories_goal or 2000,
        }
        result = {
            "daily_calories": round(goals["calories"]),
            "protein_target": round(goals["protein"]),
            "tips": [
                f"Aim for about {goals['protein'] / 3:.0f}g protein per meal.",
                f"Keep each meal near {goals['calories'] / 3:.0f} kcal and {goals['carbs'] / 3:.0f}g carbs.",
                "Drink plenty of water through the day.",
            ],
            "weekly_plan": {},
        }
        if not available_items:
            return result

        ai_plan = await self._ask_gemini_for_plan(goal, current_weight, target_weight, goals, available_items)
        if ai_plan:
            return {**result, **ai_plan}
        return {**result, "weekly_plan": build_rule_based_plan(available_items, goals)}

    async def _ask_gemini_for_plan(self, goal, current_weight, target_weight, goals, available_items) -> Dict:
        catalog = [
            {
                "id": i["item_id"],
                "name": i["name"],
                "category": i.get("category"),
                **{k: i.get("nutrition", {}).get(k, 0) for k in goals},
            }
            for i in available_items
        ]
        text = await ask_gemini(f"""
        You are a nutritionist for a college campus. Create a 7-day meal plan using ONLY the canteen items below.

        Goal: {goal}. Current weight: {current_weight} kg. Target weight: {target_weight} kg.
        DAILY targets (breakfast + lunch + dinner together): {goals['protein']}g protein,
        {goals['carbs']}g carbs, {goals['calories']} kcal.

        Items: {json.dumps(catalog)}

        Vary the meals from day to day. Reply with ONLY this JSON, for Monday to Sunday:
        {{"tips": ["three short, specific tips"],
          "weekly_plan": {{"Monday": {{"breakfast": "item id", "lunch": "item id", "dinner": "item id"}}}}}}
        """)
        match = re.search(r'\{[\s\S]*\}', text)
        if not match:
            return {}
        try:
            data = json.loads(match.group())
            by_id = {i["item_id"]: i for i in available_items}
            plan = {}
            for day in DAYS:
                chosen = data["weekly_plan"][day]
                # An invented item id raises KeyError, and the rule-based plan is used instead
                plan[day] = {meal: _meal_entry(by_id[chosen[meal]]) for meal in MEAL_CATEGORIES}
            reply = {"weekly_plan": plan}
            if data.get("tips"):
                reply["tips"] = [str(tip) for tip in data["tips"]]
            return reply
        except (ValueError, KeyError, TypeError) as e:
            logger.warning(f"Unusable Gemini diet plan: {e!r}")
            return {}

    async def get_crew_assistance(self, query: str, context: Dict = None) -> Dict:
        """
        AI assistant for crew operational guidance.
        Clear, professional, fast-action oriented responses.
        """
        query_lower = query.lower()

        # Regex patterns for entities
        token_pattern = re.search(r'\b(\d{6,7})\b', query) # Matches 6 or 7 digit tokens
        
        # 1. Verify Token
        if any(word in query_lower for word in ["verify", "check", "token"]) and token_pattern:
            token = token_pattern.group(1)
            return {
                "response": f"Verifying token #{token}...",
                "action": "verify_token",
                "entity": token
            }

        # 2. Show Pending Orders
        if any(word in query_lower for word in ["pending", "orders", "show", "list", "queue"]):
            return {
                "response": "Fetching pending orders...",
                "action": "show_orders"
            }
        
        # 3. Priority Checks
        if any(word in query_lower for word in ["delay", "late", "priority", "alert"]):
            return {
                "response": "Checking for priority alerts...",
                "action": "show_priority"
            }
        
        # 4. General Help / Status Explanations
        if "status" in query_lower or "explain" in query_lower:
             return {
                "response": "Status Guide:\n• **Requested**: New order\n• **Accepted**: You acknowledged it\n• **Preparing**: Cooking in progress\n• **Ready**: Waiting for pickup\n• **Completed**: Handed over",
                "action": "info"
            }

        # Default fallback
        return {
            "response": "I can help with:\n• Checking pending orders\n• Verifying tokens (e.g., 'Verify 6149834')\n• Checking priority alerts",
            "action": "help"
        }

    async def generate_management_insights(self, analytics_data: Dict) -> Dict:
        """
        Generate AI-driven business insights and recommendations for management.
        Professional, insight-driven, executive-level.
        """
        insights = []
        recommendations = []
        
        total_orders = analytics_data.get('total_orders', 0)
        total_revenue = analytics_data.get('total_revenue', 0)
        avg_order_value = analytics_data.get('average_order_value', 0)
        top_items = analytics_data.get('top_items', [])
        peak_hours = analytics_data.get('peak_hours', {})
        
        # Revenue insights
        if total_revenue > 0:
            insights.append({
                "type": "revenue",
                "title": "Revenue Performance",
                "message": f"Total revenue: ₹{total_revenue:.2f} from {total_orders} orders",
                "metric": total_revenue
            })
        
        # Average order value insights
        if avg_order_value > 0:
            if avg_order_value < 100:
                recommendations.append({
                    "priority": "high",
                    "category": "pricing",
                    "title": "Increase Average Order Value",
                    "suggestion": "Current AOV is ₹{:.2f}. Consider introducing combo offers to increase basket size.".format(avg_order_value)
                })
            else:
                insights.append({
                    "type": "performance",
                    "title": "Strong AOV",
                    "message": f"Average order value of ₹{avg_order_value:.2f} indicates healthy spending",
                    "metric": avg_order_value
                })
        
        # Top items insights
        if top_items and len(top_items) > 0:
            top_item = top_items[0]
            insights.append({
                "type": "demand",
                "title": "Most Popular Item",
                "message": f"{top_item['item_name']} is your top seller with {top_item['quantity']} sold",
                "metric": top_item['quantity']
            })
            
            recommendations.append({
                "priority": "medium",
                "category": "inventory",
                "title": "Stock Optimization",
                "suggestion": f"Ensure adequate stock of {top_item['item_name']} during peak hours to avoid stockouts."
            })
        
        # Peak hours insights
        if peak_hours:
            peak_hour = max(peak_hours.items(), key=lambda x: x[1])[0] if peak_hours else None
            if peak_hour:
                insights.append({
                    "type": "timing",
                    "title": "Peak Hour Identified",
                    "message": f"Highest order volume at {peak_hour}",
                    "metric": peak_hours[peak_hour]
                })
                
                recommendations.append({
                    "priority": "high",
                    "category": "operations",
                    "title": "Staffing Optimization",
                    "suggestion": f"Increase staff during {peak_hour} to handle demand efficiently."
                })
        
        return {
            "insights": insights,
            "recommendations": recommendations,
            "summary": f"Analyzed {total_orders} orders. {len(recommendations)} actionable recommendations generated."
        }

    async def predict_peak_hours(self, orders: List[Dict]) -> Dict:
        """
        Analyze order timestamps to identify peak hours.
        """
        from collections import defaultdict
        
        hour_counts = defaultdict(int)
        
        for order in orders:
            try:
                hour_counts[parse_stored_date(order['created_at']).astimezone(LOCAL_TZ).hour] += 1
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        
        # Format for display
        peak_hours = {}
        for hour, count in hour_counts.items():
            time_str = f"{hour:02d}:00 - {hour:02d}:59"
            peak_hours[time_str] = count
        
        # Find peak hour
        if peak_hours:
            peak_time = max(peak_hours.items(), key=lambda x: x[1])
            return {
                "peak_hours": dict(sorted(peak_hours.items())),
                "busiest_hour": peak_time[0],
                "busiest_hour_orders": peak_time[1]
            }
        
        return {"peak_hours": {}, "busiest_hour": None, "busiest_hour_orders": 0}

ai_service = AIService()

