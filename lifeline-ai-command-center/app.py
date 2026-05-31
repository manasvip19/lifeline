from flask import (
    Flask,
    render_template,
    request,
    jsonify,
    send_file,
    redirect,
    url_for,
    session
)

import os
import json
import random
import uuid
import sqlite3
from datetime import datetime

import requests
import pandas as pd
import numpy as np

from dotenv import load_dotenv

from geopy.distance import geodesic

import google.generativeai as genai

from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer
)

from reportlab.lib.styles import getSampleStyleSheet

import qrcode

import openrouteservice

# ==========================================
# LOAD ENVIRONMENT VARIABLES
# ==========================================

load_dotenv()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
OPENWEATHER_KEY = os.getenv("OPENWEATHER_API_KEY")
ORS_API_KEY = os.getenv("ORS_API_KEY")
SECRET_KEY = os.getenv("SECRET_KEY", "lifeline-secret")

print("GEMINI KEY LOADED:", bool(GEMINI_API_KEY))

# ==========================================
# GEMINI CONFIG
# ==========================================

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

# ==========================================
# FLASK APP
# ==========================================

app = Flask(__name__)
app.secret_key = SECRET_KEY

# ==========================================
# ORS CLIENT
# ==========================================

ors_client = None

if ORS_API_KEY:
    try:
        ors_client = openrouteservice.Client(key=ORS_API_KEY)
    except:
        ors_client = None

# ==========================================
# DATABASE
# ==========================================

DB_NAME = "lifeline.db"


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():

    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS emergency_cases(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sos_id TEXT,
        patient_name TEXT,
        emergency_type TEXT,
        priority TEXT,
        hospital TEXT,
        latitude REAL,
        longitude REAL,
        created_at TEXT
    )
    """)

    conn.commit()
    conn.close()


init_db()

# ==========================================
# SOS ID GENERATOR
# ==========================================

def generate_sos_id():
    return "SOS-" + uuid.uuid4().hex[:8].upper()

# ==========================================
# PRIORITY ENGINE
# ==========================================

def calculate_priority(emergency):

    emergency = emergency.lower()

    if "heart" in emergency:
        return "CRITICAL"

    if "stroke" in emergency:
        return "CRITICAL"

    if "accident" in emergency:
        return "HIGH"

    if "burn" in emergency:
        return "HIGH"

    if "poison" in emergency:
        return "HIGH"

    return "MEDIUM"

# ==========================================
# SURVIVAL PREDICTION
# ==========================================

def survival_score(priority):

    mapping = {
        "CRITICAL": random.randint(60, 85),
        "HIGH": random.randint(75, 92),
        "MEDIUM": random.randint(88, 98)
    }

    return mapping.get(priority, 90)

# ==========================================
# WEATHER API
# ==========================================

def get_weather(lat, lon):

    if not OPENWEATHER_KEY:
        return {
            "temperature": 30,
            "humidity": 65,
            "condition": "Clear"
        }

    try:

        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?lat={lat}&lon={lon}"
            f"&appid={OPENWEATHER_KEY}"
            f"&units=metric"
        )

        response = requests.get(url, timeout=10)

        data = response.json()

        return {
            "temperature": round(data["main"]["temp"]),
            "humidity": data["main"]["humidity"],
            "condition": data["weather"][0]["main"]
        }

    except Exception:

        return {
            "temperature": 30,
            "humidity": 65,
            "condition": "Unknown"
        }

# ==========================================
# GEMINI AI COPILOT
# ==========================================

def get_ai_guidance(emergency):

    if not GEMINI_API_KEY:

        return [
            "Stay calm.",
            "Share location with responders.",
            "Monitor patient breathing.",
            "Keep emergency access clear."
        ]

    try:

        model = genai.GenerativeModel("gemini-2.0-flash")

        prompt = f"""
        Emergency: {emergency}

        Give 5 short emergency response steps.
        """

        response = model.generate_content(prompt)

        lines = response.text.split("\n")

        cleaned = []

        for item in lines:
            item = item.strip()
            if item:
                cleaned.append(item)

        return cleaned[:5]

    except:

        return [
            "Stay calm.",
            "Call emergency services.",
            "Monitor patient condition."
        ]
# ==========================================
# HOSPITAL DATA ENGINE
# ==========================================

def get_mock_hospitals(lat, lon):

    hospitals = [

        {
            "name": "Apollo Hospital",
            "lat": lat + 0.02,
            "lon": lon + 0.02,
            "beds": random.randint(80, 300),
            "rating": 4.8
        },

        {
            "name": "Yashoda Hospital",
            "lat": lat + 0.01,
            "lon": lon + 0.01,
            "beds": random.randint(50, 250),
            "rating": 4.7
        },

        {
            "name": "Care Hospital",
            "lat": lat + 0.03,
            "lon": lon + 0.015,
            "beds": random.randint(100, 400),
            "rating": 4.6
        },

        {
            "name": "AIG Hospital",
            "lat": lat + 0.04,
            "lon": lon + 0.02,
            "beds": random.randint(120, 350),
            "rating": 4.9
        }
    ]

    ranked = []

    for hospital in hospitals:

        distance = geodesic(
            (lat, lon),
            (hospital["lat"], hospital["lon"])
        ).km

        score = round(
            (hospital["rating"] * 20)
            +
            (hospital["beds"] * 0.1)
            -
            distance
        )

        hospital["distance"] = round(distance, 2)
        hospital["score"] = score

        ranked.append(hospital)

    ranked.sort(
        key=lambda x: x["score"],
        reverse=True
    )

    return ranked

# ==========================================
# ROUTE CALCULATOR
# ==========================================

def get_route(
    user_lat,
    user_lon,
    hospital_lat,
    hospital_lon
):

    if not ors_client:
        return {
            "distance": 8.5,
            "duration": 14
        }

    try:

        coords = [
            [user_lon, user_lat],
            [hospital_lon, hospital_lat]
        ]

        route = ors_client.directions(
            coordinates=coords,
            profile='driving-car'
        )

        summary = route["routes"][0]["summary"]

        return {
            "distance":
                round(
                    summary["distance"] / 1000,
                    2
                ),

            "duration":
                round(
                    summary["duration"] / 60
                )
        }

    except:

        return {
            "distance": 8.5,
            "duration": 14
        }

# ==========================================
# LOCATION NAME
# ==========================================

def get_location_name(lat, lon):

    try:

        url = (
            "https://nominatim.openstreetmap.org/reverse"
        )

        params = {
            "lat": lat,
            "lon": lon,
            "format": "json"
        }

        response = requests.get(
            url,
            params=params,
            headers={
                "User-Agent": "LifeLineAI"
            }
        )

        data = response.json()

        return data.get(
            "display_name",
            "Unknown Location"
        )

    except:

        return "Unknown Location"

# ==========================================
# DRONE ETA
# ==========================================

def drone_eta(priority):

    if priority == "CRITICAL":
        return random.randint(3, 5)

    if priority == "HIGH":
        return random.randint(5, 8)

    return random.randint(8, 12)

# ==========================================
# PDF REPORT
# ==========================================

def generate_pdf(case_data):

    os.makedirs(
        "reports",
        exist_ok=True
    )

    pdf_path = (
        f"reports/{case_data['sos_id']}.pdf"
    )

    doc = SimpleDocTemplate(pdf_path)

    styles = getSampleStyleSheet()

    elements = []

    elements.append(
        Paragraph(
            "LifeLine AI Emergency Report",
            styles["Title"]
        )
    )

    elements.append(Spacer(1, 20))

    elements.append(
        Paragraph(
            f"SOS ID: {case_data['sos_id']}",
            styles["Normal"]
        )
    )

    elements.append(
        Paragraph(
            f"Patient: {case_data['name']}",
            styles["Normal"]
        )
    )

    elements.append(
        Paragraph(
            f"Emergency: {case_data['emergency']}",
            styles["Normal"]
        )
    )

    elements.append(
        Paragraph(
            f"Priority: {case_data['priority']}",
            styles["Normal"]
        )
    )

    elements.append(
        Paragraph(
            f"Hospital: {case_data['hospital']}",
            styles["Normal"]
        )
    )

    elements.append(
        Paragraph(
            f"Generated: {datetime.now()}",
            styles["Normal"]
        )
    )

    doc.build(elements)

    return pdf_path

# ==========================================
# QR CODE
# ==========================================

def generate_qr(case_data):

    os.makedirs(
        "static/qr",
        exist_ok=True
    )

    qr_path = (
        f"static/qr/{case_data['sos_id']}.png"
    )

    qr = qrcode.make(
        json.dumps(case_data)
    )

    qr.save(qr_path)

    return qr_path

# ==========================================
# SAVE EMERGENCY
# ==========================================

def save_case(
    sos_id,
    patient,
    emergency,
    priority,
    hospital,
    lat,
    lon
):

    conn = get_db()

    cur = conn.cursor()

    cur.execute(
        """
        INSERT INTO emergency_cases(
        sos_id,
        patient_name,
        emergency_type,
        priority,
        hospital,
        latitude,
        longitude,
        created_at
        )
        VALUES(?,?,?,?,?,?,?,?)
        """,
        (
            sos_id,
            patient,
            emergency,
            priority,
            hospital,
            lat,
            lon,
            str(datetime.now())
        )
    )

    conn.commit()
    conn.close()

# ==========================================
# ANALYTICS ENGINE
# ==========================================

def analytics_data():

    conn = get_db()

    cur = conn.cursor()

    cur.execute(
        "SELECT * FROM emergency_cases"
    )

    rows = cur.fetchall()

    conn.close()

    total = len(rows)

    heart = len(
        [
            x for x in rows
            if "heart"
            in x["emergency_type"].lower()
        ]
    )

    stroke = len(
        [
            x for x in rows
            if "stroke"
            in x["emergency_type"].lower()
        ]
    )

    accident = len(
        [
            x for x in rows
            if "accident"
            in x["emergency_type"].lower()
        ]
    )

    return {
        "total": total,
        "heart": heart,
        "stroke": stroke,
        "accident": accident,
        "recent": rows[-10:]
    }

# ==========================================
# HOME PAGE
# ==========================================

@app.route("/")
def home():
    return render_template("index.html")

# ==========================================
# EMERGENCY PREDICTION
# ==========================================

@app.route("/predict", methods=["POST"])
def predict():

    name = request.form.get(
        "name",
        "Unknown"
    )

    emergency = request.form.get(
        "emergency",
        "General Emergency"
    )

    try:
        lat = float(
            request.form.get("latitude", 17.3850)
        )

        lon = float(
            request.form.get("longitude", 78.4867)
        )

    except:
        lat = 17.3850
        lon = 78.4867

    sos_id = generate_sos_id()

    priority = calculate_priority(
        emergency
    )

    survival = survival_score(
        priority
    )

    weather = get_weather(
        lat,
        lon
    )

    hospitals = get_mock_hospitals(
        lat,
        lon
    )

    best_hospital = hospitals[0]

    route_info = get_route(
        lat,
        lon,
        best_hospital["lat"],
        best_hospital["lon"]
    )

    location_name = get_location_name(
        lat,
        lon
    )

    drone_time = drone_eta(
        priority
    )

    ai_steps = get_ai_guidance(
        emergency
    )

    save_case(
        sos_id,
        name,
        emergency,
        priority,
        best_hospital["name"],
        lat,
        lon
    )

    case_data = {

        "sos_id": sos_id,
        "name": name,
        "emergency": emergency,
        "priority": priority,
        "hospital": best_hospital["name"]

    }

    generate_pdf(case_data)

    generate_qr(case_data)

    return render_template(
        "result.html",

        sos_id=sos_id,

        name=name,

        emergency=emergency,

        priority=priority,

        survival_score=survival,

        weather=weather,

        hospitals=hospitals,

        hospital=best_hospital,

        route=route_info,

        location_name=location_name,

        drone_eta=drone_time,

        ai_steps=ai_steps,

        user_lat=lat,

        user_lon=lon
    )

# ==========================================
# DOWNLOAD PDF REPORT
# ==========================================

@app.route("/download-report/<sos_id>")
def download_report(sos_id):

    pdf_path = (
        f"reports/{sos_id}.pdf"
    )

    if os.path.exists(pdf_path):

        return send_file(
            pdf_path,
            as_attachment=True
        )

    return "Report Not Found"

# ==========================================
# DASHBOARD
# ==========================================

@app.route("/dashboard")
def dashboard():

    data = analytics_data()

    return render_template(
        "dashboard.html",

        total_cases=data["total"],

        heart_attacks=data["heart"],

        accidents=data["accident"],

        strokes=data["stroke"],

        recent_cases=data["recent"]
    )

# ==========================================
# ANALYTICS PAGE
# ==========================================

@app.route("/analytics")
def analytics():

    data = analytics_data()

    return render_template(
        "analytics.html",

        total_cases=data["total"],

        heart_attacks=data["heart"],

        accidents=data["accident"],

        strokes=data["stroke"],

        recent_cases=data["recent"]
    )

# ==========================================
# LIVE METRICS API
# ==========================================

@app.route("/api/live-stats")
def live_stats():

    data = analytics_data()

    return jsonify({

        "total_cases":
            data["total"],

        "heart_attacks":
            data["heart"],

        "accidents":
            data["accident"],

        "strokes":
            data["stroke"],

        "active_ambulances":
            random.randint(
                1000,
                3500
            ),

        "response_efficiency":
            random.randint(
                88,
                99
            )
    })

# ==========================================
# CHART API
# ==========================================

@app.route("/api/chart-data")
def chart_data():

    return jsonify({

        "labels": [
            "Heart",
            "Stroke",
            "Accident",
            "Burn",
            "Poison",
            "General"
        ],

        "values": [

            random.randint(100, 250),

            random.randint(50, 180),

            random.randint(200, 450),

            random.randint(20, 100),

            random.randint(10, 70),

            random.randint(50, 200)

        ]
    })

# ==========================================
# GEMINI CHAT API
# ==========================================

@app.route(
    "/api/copilot",
    methods=["POST"]
)
def ai_copilot():

    data = request.json

    user_message = data.get(
        "message",
        ""
    )

    if not GEMINI_API_KEY:

        return jsonify({
            "response":
            "Gemini API Key Missing"
        })

    try:

        model = genai.GenerativeModel(
            "gemini-2.0-flash"
        )

        prompt = f"""
        You are LifeLine AI.

        User Query:
        {user_message}

        Provide emergency
        guidance in simple language.
        """

        response = model.generate_content(
            prompt
        )

        return jsonify({
            "response":
            response.text
        })

    except Exception as e:

        print(e)

        return jsonify({
        "response":
        "LifeLine AI service is temporarily unavailable. Please check API configuration."
    })

# ==========================================
# ADMIN LOGIN
# ==========================================

@app.route(
    "/admin/login",
    methods=["GET", "POST"]
)
def admin_login():

    if request.method == "POST":

        username = request.form.get(
            "username"
        )

        password = request.form.get(
            "password"
        )

        if (
            username == "admin"
            and
            password == "lifeline123"
        ):

            session["admin"] = True

            return redirect(
                url_for(
                    "admin_panel"
                )
            )

    return """
    <h2>Admin Login</h2>

    <form method='POST'>

    <input
    name='username'
    placeholder='Username'>

    <br><br>

    <input
    name='password'
    type='password'
    placeholder='Password'>

    <br><br>

    <button>
    Login
    </button>

    </form>
    """

# ==========================================
# ADMIN PANEL
# ==========================================

@app.route("/admin")
def admin_panel():

    if not session.get("admin"):

        return redirect(
            url_for(
                "admin_login"
            )
        )

    conn = get_db()

    cur = conn.cursor()

    cur.execute(
        """
        SELECT *
        FROM emergency_cases
        ORDER BY id DESC
        """
    )

    cases = cur.fetchall()

    conn.close()

    html_parts = [
        "<h1>\n",
        "LifeLine AI Admin Panel\n",
        "</h1>\n\n",
        "<table border='1' cellpadding='10'>\n\n",
        "<tr>\n",
        "<th>SOS</th>\n",
        "<th>Patient</th>\n",
        "<th>Emergency</th>\n",
        "<th>Priority</th>\n",
        "<th>Hospital</th>\n",
        "</tr>\n",
    ]

    for case in cases:
        html_parts.append(
            "<tr>\n"
            f"<td>{case['sos_id']}</td>\n"
            f"<td>{case['patient_name']}</td>\n"
            f"<td>{case['emergency_type']}</td>\n"
            f"<td>{case['priority']}</td>\n"
            f"<td>{case['hospital']}</td>\n"
            "</tr>\n"
        )

    html_parts.append("</table>")

    return "".join(html_parts)

# ==========================================
# HEALTH CHECK
# ==========================================

@app.route("/health")
def health():

    return jsonify({

        "status": "running",

        "platform":
            "LifeLine AI",

        "timestamp":
            str(datetime.now())

    })

# ==========================================
# RUN APPLICATION
# ==========================================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=5000,
        debug=True
    )
@app.route("/hospitals")
def hospitals():
    return render_template("hospitals.html")

@app.route("/ambulances")
def ambulances():
    return render_template("ambulances.html")

@app.route("/settings")
def settings():
    return render_template("settings.html")
@app.route("/test-gemini")
def test_gemini():
    try:
        model = genai.GenerativeModel("gemini-pro")
        response = model.generate_content("Say hello")
        return response.text
    except Exception as e:
        return str(e)