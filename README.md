# Canteen Management System - Campus Bites
An advanced, real-time platform that streamlines canteen operations for universities, allowing students to order food seamlessly and vendors to manage orders efficiently with AI-powered recommendations and automated payments.

## Live Demo
🌐 **[campus-bites-navy.vercel.app](https://campus-bites-navy.vercel.app)**

The backend runs on a free plan and sleeps when unused, so the first load can take about a minute.

## Demo Video
[![Campus Bites demo: ordering, crew dashboard, AI Nutritionist and analytics](docs/demo.gif)](docs/demo.mp4)

▶️ **[Watch the full demo with voice-over](docs/demo.mp4)** (1 min 48 s, captions included). It shows a student ordering, the crew preparing the order, live tracking, the AI Nutritionist and the management dashboard. The narration is an AI voice, and all data shown is demo data.

## Table of Contents
- [Live Demo](#live-demo)
- [Demo Video](#demo-video)
- [Quick Start](#quick-start)
- [Overview](#overview)
- [Application URLs](#application-urls)
- [Running the Application](#running-the-application)
- [Environment Variables](#environment-variables)
- [Testing](#testing)
- [Database Seeding](#database-seeding)
- [API Overview](#api-overview)
- [Development Guidelines](#development-guidelines)
- [Important Notes](#important-notes)

## Quick Start
### Prerequisites
- **Python 3.8+**
- **Node.js 18+**
- **MongoDB** (Local or Atlas)

### Swift Run (Windows Only)
You can set up and run the entire system in minutes using the provided PowerShell script (assuming local MongoDB is running):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\start_app.ps1
```

Access the apps:
- **Frontend App**: `http://localhost:3000`
- **Backend API**: `http://localhost:8001/docs`

## Overview
### Features
#### For Students
- **Ordering**: Browse menus, add to cart and check out. One order goes to one canteen.
- **Real-Time Tracking**: Live order status (Requested, Preparing, Ready, Completed) via WebSockets.
- **AI Meal Planner**: AI Nutritionist chat (suggests dishes from the live menu, answers nutrition questions, remembers follow-ups such as "veg only" or "something else"), weekly diet plan and protein planner. Uses Gemini when configured, rules otherwise.
- **Spending Analytics**: Daily, weekly and monthly totals, by category and flavour.
- **Ratings**: Rate completed orders.

#### For Canteen Crew
- **Order Dashboard**: Accept, reject and progress orders in real time. Opens on your own canteen; switch to any other from the header.
- **Token Verification**: Verify a student's token at pickup.

#### For Management
- **Analytics**: Revenue, top items, peak hours, frequent combos (Apriori) and insights, per canteen or overall.
- **Menu Management**: Add, edit, restock, disable or delete items.

### 📚 Documentation
| Document | Description |
|---|---|
| `README.md` | System architecture and setup instructions |
| `frontend/README.md` | Specific frontend guidelines and UI structure |
| `backend/.env.example` | Every backend setting, with comments |
| `PAYMENT_TESTING_GUIDE.md` | Guide for testing payments |
| `auth_testing.md` | Testing strategies for JWT Authentication |

### Tech Stack
| Component | Technology |
|---|---|
| Frontend App | React.js (CRACO) + TailwindCSS + Radix UI + Framer Motion |
| Backend API | FastAPI + Motor (MongoDB Async) + Uvicorn |
| Database | MongoDB |
| Real-time Updates | Socket.IO (Python & Client) |
| Payment Gateway | Razorpay (simulated by default) |
| AI Integration | Google Gemini + Apriori (mlxtend) |

## Application URLs
| Application | Local URL | Description |
|---|---|---|
| Backend API | `http://localhost:8001/docs` | FastAPI Server & Swagger Interactive Docs |
| Frontend App | `http://localhost:3000` | Web App for Students, Crew, and Management |
| Database | `mongodb://localhost:27017` | Local MongoDB Connection (if used) |

## Running the Application
### 1. Database Setup (MongoDB)
**Windows**
- Download and install MongoDB Community Server: https://www.mongodb.com/try/download/community
- Start the MongoDB service if it isn't running automatically.
- Default port is `27017`.
- Create a database named `campus_bites` (this happens automatically on first connect).

### 2. Backend Setup
Open a new terminal (e.g., PowerShell) and run:

```powershell
cd backend

# Create virtual environment
python -m venv venv
.\venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Run server
uvicorn server:socket_app --host 0.0.0.0 --port 8001 --reload
```
API docs available at: `http://localhost:8001/docs`

### 3. Frontend App
Open a separate terminal and run:

```powershell
cd frontend

# Install dependencies (use legacy-peer-deps to avoid conflicts)
npm install --legacy-peer-deps

# Start dev server
npm start
```
App available at: `http://localhost:3000`

## Environment Variables
Copy `backend/.env.example` to `backend/.env` and fill it in. The main ones:
| Variable | Required | Description |
|---|---|---|
| `MONGO_URL`, `DB_NAME` | Yes | MongoDB connection and database name |
| `JWT_SECRET` | Yes | Long random value. The server refuses to start without one |
| `CORS_ORIGINS` | In production | Frontend URLs, comma separated, e.g. `https://your-app.vercel.app`. `*` is ignored |
| `CREW_SIGNUP_CODE`, `MANAGEMENT_SIGNUP_CODE` | For staff signup | Invite codes. Signup is disabled while they are empty |
| `EMAIL_FROM` + `BREVO_API_KEY` (or `SMTP_*`) | In production | Sends student OTPs. Without them OTPs print in the backend terminal. Render's free plan blocks SMTP, so use Brevo there |
| `RAZORPAY_ENABLED`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` | No | Real payments; simulated unless enabled |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | No | AI replies |

The frontend needs `REACT_APP_BACKEND_URL` (in `frontend/.env`, or in Vercel), e.g. `https://your-api.onrender.com`.

## Testing
### Backend (FastAPI & Pytest)
Needs MongoDB running locally. Tests use a temporary database and never the one in `.env`
(set `TEST_MONGO_URL` if yours is not on `localhost:27017`).
```powershell
cd backend
.\venv\Scripts\Activate.ps1
pytest
```

### Frontend (React / Jest)
```powershell
cd frontend
# Run tests
npm test
```

## Database Seeding
To populate the database with initial admin, canteens, items, and dummy users:
```powershell
cd backend
.\venv\Scripts\Activate.ps1
python seed_data.py
```
⚠️ **This deletes all canteens, menu items, orders, crew and management accounts in the database set in `.env`.** Do not run it on a live database.

### Default Credentials (After Seeding)
| Role | Login | Password |
|---|---|---|
| Management (all) | canteenmanager@amrita.edu | admin123 |
| Management | sopanam-admin@amrita.edu / mba-admin@amrita.edu / samudra-admin@amrita.edu | sopanam123 / mba123 / samudra123 |
| Crew | crew-sopanam@campusbites.com / crew-mba@campusbites.com / crew-samudra@campusbites.com | crew123 |
| Student | CB.SC.U4CSE23001 | test123 |

⚠️ **Change these credentials in production environments!**

## API Overview
FastAPI auto-generates interactive API documentation natively.
Access it via: **`http://localhost:8001/docs`**

Core API route groupings include:
- `POST /auth/{student|crew|management}/login` (Authentication)
- `GET /canteens` (Browse vendors)
- `GET /menu/{canteen_id}` (Browse items)
- `POST /orders` (Place an order)
- `PATCH /orders/{order_id}/status` (Update order status - crew only)

## Development Guidelines
### App Screens
- **Auth**: Login, Signup (students verify by OTP, staff need an invite code)
- **Student**: Dashboard, Canteen Menu, Cart, Order Tracking, Order History, Spending, AI Meal Planner
- **Crew**: Order Dashboard
- **Management**: Analytics Dashboard, Menu Management

## Important Notes
- **WebSockets**: The platform heavily relies on Socket.IO for real-time notifications about order state progression.
- **Payments**: Simulated unless `RAZORPAY_ENABLED=true`. Unpaid orders are cancelled after 10 minutes and their stock is returned. Refunds for cancelled paid orders are manual.
- **Time zone**: "Today" and peak hours use `APP_TIMEZONE` (default `Asia/Kolkata`).
