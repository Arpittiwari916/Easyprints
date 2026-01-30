import os
import re
import sqlite3
import razorpay
from flask import Flask, send_from_directory, request, redirect, url_for, session, flash, render_template_string, g
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

# ✅ THIS MUST BE FIRST - BEFORE ANY @app.route
app = Flask(__name__)

# ✅ THEN your routes
@app.route('/robots.txt')
def robots_txt():
    return send_from_directory('.', 'robots.txt')

@app.route('/favicon.ico')
def favicon():
    return app.send_static_file('favicon.ico')

@app.route('/sitemap.xml')
def sitemap():
    return send_from_directory('.', 'sitemap.xml')

app.secret_key = os.environ.get("FLASK_SECRET_KEY", "fallback-dev-secret")
UPLOAD_FOLDER = os.path.join(os.getcwd(), 'uploads')
DB_PATH = os.path.join(os.getcwd(), 'users.db')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
if not os.path.exists('static'):
    os.makedirs('static')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER


RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET")

if not RAZORPAY_KEY_ID or not RAZORPAY_KEY_SECRET:
    print("WARNING: Razorpay keys missing. Payments disabled.")
    razorpay_client = None
else:
    razorpay_client = razorpay.Client(
        auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET)
    )



def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DB_PATH)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    with app.app_context():
        db = get_db()

        # Original base tables
        db.execute("""CREATE TABLE IF NOT EXISTS users (
            uid TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            department TEXT NOT NULL,
            password_hash TEXT NOT NULL
        );""")

        db.execute("""CREATE TABLE IF NOT EXISTS prints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT,
            filename TEXT,
            pages INTEGER,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );""")

        db.execute("""CREATE TABLE IF NOT EXISTS suggestions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            uid TEXT,
            side_preference TEXT,
            suggestion TEXT,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );""")
        db.commit()

        # Helper function to check if column exists
        def column_exists(table, column):
            rows = db.execute(f"PRAGMA table_info({table});").fetchall()
            for r in rows:
                if r["name"] == column:
                    return True
            return False

        # Add points column to users (EASY COINS)
        if not column_exists("users", "points"):
            db.execute("ALTER TABLE users ADD COLUMN points INTEGER DEFAULT 0;")
            db.commit()

        # ✅ NEW: Add college column to users
        if not column_exists("users", "college"):
            db.execute("ALTER TABLE users ADD COLUMN college TEXT;")
            db.commit()

        # Add tier column to users
        if not column_exists("users", "tier"):
            db.execute("ALTER TABLE users ADD COLUMN tier TEXT DEFAULT 'Blue';")
            db.commit()

        # Add extra columns to prints table
        added = False
        extras = [
            ("prints", "category", "TEXT"),
            ("prints", "delivery_location", "TEXT"),
            ("prints", "delivery_slot", "TEXT"),
            ("prints", "price_per_page", "INTEGER"),
            ("prints", "total_amount", "INTEGER"),
            ("prints", "discount_rupees", "INTEGER DEFAULT 0"),
            ("prints", "points_used", "INTEGER DEFAULT 0"),
            ("prints", "points_earned", "INTEGER DEFAULT 0"),
            ("prints", "requirement_text", "TEXT"),
            ("prints", "payment_status", "TEXT DEFAULT 'PENDING'")
        ]

        for table, col, coltype in extras:
            if not column_exists(table, col):
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype};")
                added = True

        if added:
            db.commit()

# Call init_db() at the end of your file (AFTER all routes)



def is_valid_uid(uid):
    return re.fullmatch(r'\d{8}', uid) is not None

# Helper: compute price per page according to final rules
def compute_price_per_page(pages, category, requirement_text=""):
    # Normal Prints: tiered pricing
    if category == "Normal Prints":
        if pages <= 9:
            return 5
        elif pages <= 20:
            return 4
        else:
            return 3

    # Color Prints fixed rate
    if category == "Color Prints":
        return 10

    # Poster: determine from requirement_text (small/medium/large)
    if category == "Poster":
        req = (requirement_text or "").lower()
        # look for keywords
        if "small" in req or "s " in req or req.strip() in ("s","sm","smallsize","small-size"):
            return 20
        if "medium" in req or "med" in req or req.strip() in ("m","md","mediumsize","medium-size"):
            return 35
        if "large" in req or "big" in req or req.strip() in ("l","lg","large-size","large-size"):
            return 50
        # if numbers explicitly mention a price use it (e.g., "₹20", "20rs")
        m = re.search(r'(\d{2,3})', requirement_text)
        if m:
            val = int(m.group(1))
            # clamp to 20..50 range
            if val < 20:
                return 20
            if val > 50:
                return 50
            return val
        # default poster price
        return 35

    # Fallback
    return 5

# ------------------- CSS & TEMPLATES (with updated buttons + JS) -------------------
CSS_STYLES = """

@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;700;800&display=swap');
/* Global Styles */
body {
    background: #0A0014;
    color: #f1f1f1;
    font-family: 'Montserrat', Arial, sans-serif;
    margin: 0;
    overflow-x: hidden;
    min-height: 100vh;
}
.stars { position: fixed; top: 0; left: 0; width: 100%; height: 100%; z-index: -1; background: transparent; }
.stars-1 { background-image: radial-gradient(2px 2px at 20px 30px, #A259FF, rgba(0,0,0,0)), radial-gradient(2px 2px at 40px 70px, #A259FF, rgba(0,0,0,0)), radial-gradient(2px 2px at 70px 40px, #FFF, rgba(0,0,0,0)); background-size: 1500px 1500px; animation: move-stars 90s linear infinite; opacity: 0.7; }
.stars-2 { background-image: radial-gradient(1px 1px at 50px 100px, #fff, rgba(0,0,0,0)), radial-gradient(1px 1px at 120px 150px, #fff, rgba(0,0,0,0)), radial-gradient(1px 1px at 80px 20px, #A259FF, rgba(0,0,0,0)); background-size: 1800px 1800px; animation: move-stars 140s linear infinite; opacity: 0.4; }
.stars-3 { background-image: radial-gradient(1.5px 1.5px at 100px 50px, #b888ff, rgba(0,0,0,0)), radial-gradient(1.5px 1.5px at 200px 100px, #b888ff, rgba(0,0,0,0)); background-size: 2000px 2000px; animation: move-stars 190s linear infinite; opacity: 0.2; }
@keyframes move-stars { from { background-position: 0 0; } to { background-position: 1500px 1500px; } }
/* ===== BACKGROUND VIDEO ===== */
#bg-video {
    position: fixed;
    top: 50%;
    left: 50%;
    min-width: 100%;
    min-height: 100%;
    width: auto;
    height: auto;
    transform: translate(-50%, -50%);
    z-index: -2;              /* behind stars & content */
    object-fit: cover;
    opacity: 0.22;            /* adjust if text becomes hard to read */
    pointer-events: none;     /* do not block clicks */
}

/* Hide video on small mobile devices if needed */
@media (max-width: 768px) {
    #bg-video {
        display: none;
    }
}

.navbar-logo img {
    transition: transform 0.25s ease;
}

.navbar-logo img:hover {
    transform: scale(1.05);
}

/* Layout and Components */
.navbar { width: 100%; background: #0A0014; padding: 0 34px; height: 68px; display: flex; align-items: center; box-shadow: 0 1px 12px rgba(0,0,0,0.5); z-index: 3; position: fixed; top: 0; left: 0; justify-content: space-between; user-select: none;}
.navbar-logo { font-weight: 800; font-size: 2rem; color: #f1f1f1; letter-spacing: 1px; cursor: default;}
.navbar-logo span { color: #A259FF; }
.navbar ul { display: flex; list-style: none; padding: 0; margin: 0; gap: 40px; align-items: center; transition: transform 0.3s ease-in-out;}
.navbar a { color: #f1f1f1; text-decoration: none; font-size: 1.2rem; font-weight: 500; padding: 8px 0; border-bottom: 2.5px solid transparent; transition: color .25s ease-in-out, border-color .25s ease-in-out;}
.navbar a:hover, .navbar a.active { color: #A259FF; border-bottom-color: #A259FF;}
.menu-btn { background: linear-gradient(135deg,#5EE7DF 0%, #9B8BFF 100%); color: #0A0014; font-size: 1.1rem; font-weight: 700; padding: 10px 40px; border-radius: 12px; cursor: pointer; transition: transform .12s ease, box-shadow .12s ease; border: none; box-shadow: 0 6px 20px rgba(91,70,255,0.12); }
.menu-btn:hover { transform: translateY(-2px); box-shadow: 0 12px 30px rgba(91,70,255,0.16); }

.main-container { max-width: 1200px; margin: 90px auto 0 auto; padding: 0 32px; transition: padding 0.3s ease;}
.hero-section { display: flex; flex-wrap: wrap; margin: 0 -32px 56px -32px; background: #1D102A; border-radius: 18px; min-height: 400px; align-items: stretch; box-shadow: 0 8px 44px 0 #000; overflow: hidden; }
.hero-left, .hero-right { flex: 1 1 350px; min-width: 320px; padding: 48px 38px; display: flex; flex-direction: column; justify-content: center;}
.hero-left { justify-content: center; align-items: flex-end; background: url('https://cdn.pixabay.com/photo/2018/02/09/16/23/abstract-3142278_1280.jpg') center/cover no-repeat; border-radius: 18px 0 0 18px; min-height: 400px; position: relative;}
.hero-left-text { background: rgba(0,0,0,0.7); color: #fff; font-size: 2.3rem; font-weight: 700; text-align: left; padding: 34px; border-radius: 15px; box-shadow: 0 7px 22px #0008; margin-top: 64px; transition: all 0.5s ease;}
.hero-right { background: none; color: #cacaca; font-size: 1.2rem; font-weight: 400;}
.hero-title { font-size: 3.5rem; font-weight: 800; margin: 64px 0 12px 0; color: #fff; letter-spacing: 0.5px;}
.hero-subtitle { font-size: 1.7rem; color: #dadada; margin-bottom: 22px;}
.hero-btn { background: linear-gradient(135deg,#A259FF 0%, #5EE7DF 100%); color: #0A0014; border: none; border-radius: 14px; font-size: 1.35rem; font-weight: 800; padding: 16px 44px; margin-top: 24px; cursor: pointer; transition: transform .12s ease, box-shadow .12s ease; box-shadow: 0 6px 22px rgba(162,89,255,0.14);}
.hero-btn:hover { transform: translateY(-3px); box-shadow: 0 14px 34px rgba(162,89,255,0.18); }
.section-block { background: #1D102A; border-radius: 22px; padding: 60px 50px 50px 50px; margin-top: 56px; margin-bottom: 30px; box-shadow: 0 5px 28px #0008; max-width: 900px; transition: all 0.5s ease;}
.section-title { font-size: 2.8rem; color: #A259FF; font-weight: 800; margin-bottom: 48px; letter-spacing: 0.5px;}
.section-content, .section-block ul, .section-block p { font-size: 1.6rem; color: #d1d5db; font-weight: 500; line-height: 1.7; margin-bottom: 38px; margin-top: 0;}
.section-block ul { padding-left: 22px;}
/* === ADVANCED GLASS-NEON INPUT + SELECT === */

.form-group {
    position: relative;
    margin-bottom: 32px;
}

.fancy-input,
.fancy-select {
    width: 100%;
    padding: 18px 18px 14px 18px;
    font-size: 1.3rem;
    font-weight: 600;
    color: #fff;
    background: rgba(255,255,255,0.05);
    border: 2px solid rgba(162,89,255,0.4);
    border-radius: 14px;
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    transition: all .3s ease;
    outline: none;
}

/* Neon glow on focus */
.fancy-input:focus,
.fancy-select:focus {
    border-color: #A259FF;
    box-shadow: 0 0 15px #a259ff88;
    background: rgba(162,89,255,0.12);
}

/* Floating label */
.fancy-label {
    position: absolute;
    top: 16px;
    left: 18px;
    font-size: 1.15rem;
    color: #b9a2d9;
    pointer-events: none;
    transition: all .25s ease;
    background: transparent;
}

.fancy-input:focus + .fancy-label,
.fancy-input:not(:placeholder-shown) + .fancy-label {
    top: -9px;
    left: 12px;
    font-size: 0.95rem;
    padding: 0 6px;
    background: #0A0014;
    color: #A259FF;
}

/* Select Box Floating Label */
.fancy-select:focus + .fancy-label,
.fancy-select.filled + .fancy-label {
    top: -9px;
    left: 12px;
    font-size: 0.95rem;
    padding: 0 6px;
    background: #0A0014;
    color: #A259FF;
}

/* Custom Dropdown Arrow */
.fancy-select {
    appearance: none;
    background-image: url("data:image/svg+xml;utf8,<svg fill='%23A259FF' height='20' width='20' viewBox='0 0 20 20'><path d='M5.516 7.548l4.484 4.486 4.484-4.486L16 9.064l-6 6-6-6z'/></svg>");
    background-repeat: no-repeat;
    background-position: 96% center;
}

/* Option hover effect */
.fancy-select option {
    background: #1b0f2a;
    color: #fff;
    padding: 14px;
}

.fancy-select option:hover {
    background: #A259FF;
    color: #0A0014;
}


/* small helper for price badge */
.price-badge { display:inline-block; font-weight:800; padding:8px 12px; border-radius:8px; background: rgba(255,255,255,0.04); color:#A259FF; margin-left:8px; }

/* responsive */
@media (max-width: 800px) {
    .navbar { padding: 0 16px; height: 60px; }
    .navbar-logo { font-size: 1.5rem; }
    .navbar ul { gap: 15px; }
    .navbar a { font-size: 1rem; }
    .menu-btn { padding: 8px 18px; font-size: 1rem; }
    .hero-section { margin: 0 0 40px 0; }
    .hero-left { min-height: 250px; border-radius: 18px 18px 0 0; }
    .hero-left-text { font-size: 1.6rem; padding: 20px; margin-top: 30px; }
    .hero-right { padding: 30px 20px; }
    .hero-title { font-size: 2.5rem; margin: 30px 0 10px 0; }
    .hero-subtitle { font-size: 1.4rem; }
    .main-container { padding: 0 16px; margin-top: 70px; }
    .section-block { padding: 30px 20px; margin-top: 40px; }
    .section-title { font-size: 2.2rem; margin-bottom: 30px; }
    .section-content, .section-block ul, .section-block p { font-size: 1.3rem; line-height: 1.5; margin-bottom: 25px; }
    input[type="text"], input[type="file"], textarea, input[type="number"], input[type="password"], select { font-size: 1.2rem; padding: 12px 18px; margin-bottom: 20px; }
    button, .payment-btn { font-size: 1.1rem; padding: 12px 30px; }
}
@media (max-width: 600px) {
    .navbar ul { display: none; }
    .hero-left, .hero-right { min-width: 100%; flex: 0 0 100%; }
}
/* ===== HAMBURGER MENU ===== */

.hamburger {
    font-size: 2rem;
    cursor: pointer;
    color: #A259FF;
    user-select: none;
}

/* Overlay */
#menu-overlay {
    position: fixed;
    inset: 0;
    background: rgba(0,0,0,0.6);
    display: none;
    z-index: 998;
}

/* Side Drawer */
#side-drawer {
    position: fixed;
    top: 0;
    right: -320px;
    width: 300px;
    height: 100%;
    background: rgba(18, 8, 40, 0.95);
    backdrop-filter: blur(16px);
    box-shadow: -8px 0 30px rgba(0,0,0,0.8);
    transition: right 0.35s ease;
    z-index: 999;
    display: flex;
    flex-direction: column;
}

/* Header */
.drawer-header {
    padding: 24px;
    border-bottom: 1px solid #3b245c;
}
.drawer-name {
    font-size: 1.3rem;
    font-weight: 800;
}
.drawer-meta {
    font-size: 0.95rem;
    color: #ffd86a;
    margin-top: 4px;
}

/* Links */
.drawer-links a {
    padding: 18px 24px;
    display: block;
    text-decoration: none;
    color: #f1f1f1;
    font-size: 1.15rem;
    font-weight: 600;
    border-bottom: 1px solid #2e1a4d;
}
.drawer-links a:hover {
    background: #A259FF;
    color: #0A0014;
}
/* ===== APP-LIKE PAGE TRANSITIONS ===== */
.page {
    animation: pageEnter 0.45s ease forwards;
}

@keyframes pageEnter {
    from {
        opacity: 0;
        transform: translateY(18px);
    }
    to {
        opacity: 1;
        transform: translateY(0);
    }
}

/* Link tap effect (mobile feel) */
a, button {
    -webkit-tap-highlight-color: transparent;
}
/* ===== MOBILE BOTTOM NAV ===== */
.mobile-nav {
    position: fixed;
    bottom: 0;
    left: 0;
    width: 100%;
    height: 64px;
    background: rgba(18,8,40,0.95);
    backdrop-filter: blur(14px);
    display: none;
    justify-content: space-around;
    align-items: center;
    z-index: 997;
    border-top: 1px solid #332148;
}

.mobile-nav a {
    color: #cfcfcf;
    font-size: 0.85rem;
    font-weight: 700;
    text-decoration: none;
    display: flex;
    flex-direction: column;
    align-items: center;
}

.mobile-nav a.active {
    color: #A259FF;
}

/* Show only on mobile */
@media (max-width: 768px) {
    .mobile-nav {
        display: flex;
    }
    .main-container {
        padding-bottom: 90px;
    }
}
/* ===== INTRO VIDEO OVERLAY ===== */
#intro-overlay {
    position: fixed;
    inset: 0;
    background: #0A0014;
    z-index: 9999;
    display: flex;
    align-items: center;
    justify-content: center;
    opacity: 1;
    transition: opacity 0.8s ease;
}

#intro-video {
    width: 100%;
    height: 100%;
    object-fit: cover; /* full screen */
}
@media (max-width: 768px) {
    #intro-video {
        object-fit: cover;
    }
}
#intro-overlay {
    pointer-events: none; /* ✅ allows clicks even if something goes wrong */
}

"""

LOGIN_HTML = """
<div style="text-align:center;margin-bottom:20px;">
    <img src="{{ url_for('static', filename='logo.png') }}"
         alt="EASY PRINTS Logo"
         style="height:80px;">
</div>

<!DOCTYPE html>
<html lang="en">
<head>
    <link rel="icon" href="/favicon.ico" type="image/x-icon">
    <link rel="icon" sizes="32x32" href="/favicon-32x32.png">
    <link rel="icon" sizes="16x16" href="/favicon-16x16.png">
    <meta name="google-site-verification" content="lGZ4tnXl4OYvu0uuXJ9UMmiMJsOIfDxh05cC8nhTGCU" />
    <title>EASY PRINTS Login</title>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <style>{{ css }}</style>
</head>
<body>
<div id="intro-overlay">
    <video id="intro-video"
           autoplay
           muted
           playsinline
           preload="auto">
        <source src="{{ url_for('static', filename='intro.mp4') }}" type="video/mp4">
    </video>
</div>



<video id="bg-video" autoplay muted loop playsinline>
    <source src="{{ url_for('static', filename='bg.mp4') }}" type="video/mp4">
</video>
<div class="stars">
    <div class="stars-1"></div>
    <div class="stars-2"></div>
    <div class="stars-3"></div>
</div>
<nav class="navbar">
    <a href="{{ url_for('login') }}" style="text-decoration:none;">
        <div class="navbar-logo" style="display:flex;align-items:center;gap:10px;">
            <img src="{{ url_for('static', filename='logo.png') }}"
                 alt="EASY PRINTS Logo"
                 style="height:42px;">
            <span>EASY <span>PRINTS</span></span>
        </div>
    </a>

    <ul>
        <li><a href="#" class="active">Login</a></li>
    </ul>

    <button class="menu-btn">Get Started</button>
</nav>

<div class="main-container">
    <div class="hero-section">
        <div class="hero-left">
            <div class="hero-left-text">
                Unprecedented Speed.<br> Impeccable Reliability.
            </div>
        </div>
        <div class="hero-right">
            <div class="hero-title">Welcome to EASY PRINTS</div>
            <div class="hero-subtitle">Exclusive printing portal for students</div>
            <div class="section-content">
                Login with your 8-digit college UID and password below to upload and print documents with the fastest campus turnaround.
            </div>
            <form method="post" novalidate>
               <div class="form-group">
    <input type="text" name="uid" class="fancy-input" placeholder=" " required>
    <label class="fancy-label">College UID</label>
</div>

<div class="form-group">
    <input type="password" name="password" class="fancy-input" placeholder=" " required>
    <label class="fancy-label">Password</label>
</div>

                <button type="submit" class="neon-btn">Log In</button>

            </form>
            {% with messages = get_flashed_messages(with_categories=true) %}
              {% if messages %}
                <ul class="flashes">
                {% for category, message in messages %}
                    <li class="flash-{{ category }}">{{ message | safe }}</li>
                {% endfor %}
                </ul>
              {% endif %}
            {% endwith %}
            <div class="signup-link">
                <span>Don't have an account?</span>
                <a href="{{ url_for('signup_direct') }}">Sign Up Here</a>
            </div>
        </div>
    </div>
</div>
<script>
document.addEventListener("DOMContentLoaded", () => {
    const overlay = document.getElementById("intro-overlay");
    const video = document.getElementById("intro-video");

    if (!overlay || !video) return;

    function removeIntro() {
        overlay.style.opacity = "0";
        setTimeout(() => {
            video.pause();
            video.removeAttribute("src");
            overlay.remove();
        }, 700);
    }

    // ✅ Normal case: video finishes
    video.addEventListener("ended", removeIntro);

    // ✅ Fallback: force remove after 4 seconds
    setTimeout(removeIntro, 4000);
});
</script>

</body>
</html>
"""

SIGNUP_HTML = r"""
<!DOCTYPE html>
<html>
<head>
    <link rel="icon" href="/favicon.ico" type="image/x-icon">
    <link rel="icon" sizes="32x32" href="/favicon-32x32.png">
    <link rel="icon" sizes="16x16" href="/favicon-16x16.png">

    <title>Sign Up - EASY PRINTS</title>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <style>{{ css }}</style>
</head>
<body>
<video id="bg-video" autoplay muted loop playsinline>
    <source src="{{ url_for('static', filename='bg.mp4') }}" type="video/mp4">
</video>
<div class="stars">
    <div class="stars-1"></div>
    <div class="stars-2"></div>
    <div class="stars-3"></div>
</div>
<nav class="navbar">
    <a href="{{ url_for('login') }}" style="text-decoration:none;">
        <div class="navbar-logo" style="display:flex;align-items:center;gap:10px;">
            <img src="{{ url_for('static', filename='logo.png') }}"
                 alt="EASY PRINTS Logo"
                 style="height:42px;">
            <span>EASY <span>PRINTS</span></span>
        </div>
    </a>

    <ul>
        <li><a href="#" class="active">Sign Up</a></li>
    </ul>
</nav>

<div class="main-container">
    <div class="section-block" style="max-width:500px;margin:auto;">
        <div class="section-title">First-Time Registration</div>
        <div class="section-content">Enter your details to register your account.<br>
        <span style="font-size:1.1rem;color:#aaa;">(UID must be 8 digits and cannot change after registration)</span></div>
        <form method="post">
           {% if uid is not none %}
    <input type="hidden" name="uid" value="{{ uid }}">

    <div class="form-group">
        <select name="college" class="fancy-select" required
                onchange="this.classList.add('filled')">
            <option value="" disabled selected hidden></option>
            <option value="St. Vincent Pallotti College">St. Vincent Pallotti College</option>
            <option value="Priyadarshini College">Priyadarshini College</option>
            <option value="YCCE">YCCE</option>
            <option value="Other College">Other College</option>
        </select>
        <label class="fancy-label">College Name</label>
    </div>

    <input type="text" name="name" maxlength="30" placeholder="Your Name"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="text" name="department" maxlength="60"
           placeholder="Department (e.g. IT, CSE, MECH, ...)"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="password" name="password" placeholder="Password"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="password" name="confirm_password" placeholder="Confirm Password"
           required autocomplete="off">
{% else %}

    <div class="form-group">
        <select name="college" class="fancy-select" required
                onchange="this.classList.add('filled')">
            <option value="" disabled selected hidden></option>
            <option value="St. Vincent Pallotti College">St. Vincent Pallotti College</option>
            <option value="Priyadarshini College">Priyadarshini College</option>
            <option value="YCCE">YCCE</option>
            <option value="Other College">Other College</option>
        </select>
        <label class="fancy-label">College Name</label>
    </div>

    <input type="text" name="uid" pattern="\\d{8}" maxlength="8" minlength="8"
        title="Enter your 8-digit UID (digits only)"
        placeholder="Enter your 8-digit UID (e.g., 24010053)"
        required autocomplete="off"/>

    <input type="text" name="name" maxlength="30" placeholder="Your Name"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="text" name="department" maxlength="60"
           placeholder="Department (e.g. IT, CSE, MECH, ...)"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="password" name="password" placeholder="Password"
           required autocomplete="off" style="margin-bottom:28px;">

    <input type="password" name="confirm_password" placeholder="Confirm Password"
           required autocomplete="off">
{% endif %}
<button type="submit">Sign Up</button>

        </form>
        {% with messages = get_flashed_messages(with_categories=true) %}
          {% if messages %}
            <ul class="flashes">
            {% for category, message in messages %}
                <li class="flash-{{ category }}">{{ message | safe }}</li>
            {% endfor %}
            </ul>
          {% endif %}
        {% endwith %}
    </div>
    <div class="signup-link">
        <a href="{{ url_for('login') }}">Already have an account? Log In</a>
    </div>
</div></body></html>
"""

# DASHBOARD HTML with price-calculation JS and requirement box
DASHBOARD_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <link rel="icon" href="/favicon.ico" type="image/x-icon">
    <link rel="icon" sizes="32x32" href="/favicon-32x32.png">
    <link rel="icon" sizes="16x16" href="/favicon-16x16.png">

    <title>Dashboard - EASY PRINTS</title>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <style>{{ css }}</style>
    <script src="https://checkout.razorpay.com/v1/checkout.js"></script>
    <script>
    // EASY COINS config
    var USER_COINS = {{ user_points|default(0)|int }};      // total EASY COINS
    var COINS_PER_RUPEE = 20;                               // 20 EASY COINS = ₹1
    var MAX_DISCOUNT_PERCENT = 0.25;                        // max 25% via coins

    function posterPriceFromRequirement(req) {
        if (!req) return 35;
        req = req.toLowerCase();
        if (req.includes("small") || /\b(s|sm)\b/.test(req)) return 20;
        if (req.includes("medium") || /\b(m|med)\b/.test(req)) return 35;
        if (req.includes("large") || req.includes("big") || /\b(l|lg)\b/.test(req)) return 50;
        var m = req.match(/(\d{2,3})/);
        if (m) {
            var val = parseInt(m[1]);
            if (val < 20) return 20;
            if (val > 50) return 50;
            return val;
        }
        return 35;
    }

    function computePricePerPageJS(pages, category, req) {
        pages = parseInt(pages) || 0;
        if (category === "Normal Prints") {
            if (pages <= 9) return 5;
            if (pages <= 20) return 4;
            return 3;
        }
        if (category === "Color Prints") return 10;
        if (category === "Poster") return posterPriceFromRequirement(req);
        return 5;
    }

    function updatePricePreview() {
        var pages = document.getElementById('pages').value;
        var category = document.getElementById('category').value;
        var req = document.getElementById('requirement').value;

        var priceSpan = document.getElementById('price_preview');
        var pppSpan = document.getElementById('price_per_page_span');
        var hidden = document.getElementById('order_amount_hidden');

        var coinsSlider = document.getElementById('coins_slider');
        var coinsUsedSpan = document.getElementById('coins_used_span');
        var coinsDiscountSpan = document.getElementById('coins_discount_span');
        var maxDiscountSpan = document.getElementById('max_discount_span');
        var finalPreview = document.getElementById('final_price_preview');
        var coinsHiddenInput = document.getElementById('coins_to_use_hidden');

        if (!category || !pages) {
            if (priceSpan) priceSpan.innerText = "—";
            if (pppSpan) pppSpan.innerText = "—";
            if (finalPreview) finalPreview.innerText = "—";
            if (hidden) hidden.value = "";
            if (maxDiscountSpan) maxDiscountSpan.innerText = "0";
            if (coinsUsedSpan) coinsUsedSpan.innerText = "0";
            if (coinsDiscountSpan) coinsDiscountSpan.innerText = "0";
            if (coinsHiddenInput) coinsHiddenInput.value = 0;
            if (coinsSlider) coinsSlider.value = 0;
            return;
        }

        var ppp = computePricePerPageJS(parseInt(pages), category, req);
        var total = (parseInt(pages) || 0) * ppp;

        if (pppSpan) pppSpan.innerText = "₹" + ppp + "/page";
        if (priceSpan) priceSpan.innerText = "₹" + total;

        // EASY COINS logic
        var finalPayable = total;

        if (coinsSlider) {
            // max discount allowed by rule: 25% of total
            var maxDiscountRs = Math.floor(total * MAX_DISCOUNT_PERCENT);
            var maxCoinsByOrder = maxDiscountRs * COINS_PER_RUPEE;
            var maxAllowedCoins = Math.min(USER_COINS, maxCoinsByOrder);

            coinsSlider.max = maxAllowedCoins;
            if (!coinsSlider.value || parseInt(coinsSlider.value) > maxAllowedCoins) {
                coinsSlider.value = maxAllowedCoins;
            }

            var coinsUsed = parseInt(coinsSlider.value) || 0;
            var discountRs = Math.floor(coinsUsed / COINS_PER_RUPEE);
            finalPayable = total - discountRs;
            if (finalPayable < 0) finalPayable = 0;

            if (coinsUsedSpan) coinsUsedSpan.innerText = coinsUsed;
            if (coinsDiscountSpan) coinsDiscountSpan.innerText = discountRs;
            if (maxDiscountSpan) maxDiscountSpan.innerText = maxDiscountRs;
            if (coinsHiddenInput) coinsHiddenInput.value = coinsUsed;
        }

        if (finalPreview) finalPreview.innerText = "₹" + finalPayable;
        if (hidden) hidden.value = finalPayable;
    }

    function updateCoinsUsage() {
        updatePricePreview();
    }

    function razorpayHandler(order_id, name, amount) {
        var options = {
            "key": "{{ razorpay_key_id }}",
            "amount": amount,
            "currency": "INR",
            "name": "EASY PRINTS",
            "description": "Document print payment",
            "order_id": order_id,
            "handler": function(response){
                // ✅ redirect to server to update EASY COINS
                var redirectUrl = "/payment_success?payment_id="
                    + encodeURIComponent(response.razorpay_payment_id)
                    + "&order_id=" + encodeURIComponent(order_id);
                window.location.href = redirectUrl;
            },
            "prefill": { "name": name },
            "theme": {"color": "#A259FF"}
        };
        var rzp = new Razorpay(options);
        rzp.open();
    }

    document.addEventListener('DOMContentLoaded', function(){
        var elements = ['pages','category','requirement','coins_slider'];
        elements.forEach(function(id){
            var el = document.getElementById(id);
            if (el) {
                el.addEventListener('input', updatePricePreview);
                el.addEventListener('change', updatePricePreview);
            }
        });
        updatePricePreview();
    });
    </script>

</head>
<body>
<div id="intro-overlay">
    <video id="intro-video"
           autoplay
           muted
           playsinline
           preload="auto">
        <source src="{{ url_for('static', filename='intro.mp4') }}" type="video/mp4">
    </video>
</div>


<video id="bg-video" autoplay muted loop playsinline>
    <source src="{{ url_for('static', filename='bg.mp4') }}" type="video/mp4">
</video>
<div class="stars">
    <div class="stars-1"></div>
    <div class="stars-2"></div>
    <div class="stars-3"></div>
</div>
<nav class="navbar">
    <a href="{{ url_for('dashboard') }}" style="text-decoration:none;">
        <div class="navbar-logo" style="display:flex;align-items:center;gap:10px;">
            <img src="{{ url_for('static', filename='logo.png') }}"
                 alt="EASY PRINTS Logo"
                 style="height:42px;width:auto;">
            <span>EASY <span>PRINTS</span></span>
        </div>
    </a>

    <div class="hamburger" onclick="toggleMenu()">☰</div>

    <button class="menu-btn"
            onclick="window.location.href='#delivery_payment_settings';">
        Get Started
    </button>
</nav>

<div id="menu-overlay" onclick="toggleMenu()"></div>

<div id="side-drawer">
    <div class="drawer-header">
        <div class="drawer-name">{{ name }}</div>
        <div class="drawer-meta">
            Tier: {{ user_tier }} · {{ user_points }} coins
        </div>
    </div>

    <div class="drawer-links">
        <a href="{{ url_for('dashboard') }}">Dashboard</a>
        <a href="{{ url_for('tiers_page') }}">Tier System</a>
        <a href="{{ url_for('orders_page') }}">Order History</a>
        <a href="{{ url_for('contact_page') }}">Contact Us</a>
        <a href="{{ url_for('logout') }}">Logout</a>
    </div>
</div>

<div class="main-container page">

    <div id="about" class="section-block">
        <div class="section-title">ABOUT US</div>
        <div class="section-content">
            <b>Welcome, {{ name }}!</b><br>
            EASY PRINTS streamlines document uploading and printing for the students.<br>
            Log in with your college UID to upload PDFs, images, or documents for fast and reliable campus printing.
        </div>
       <div class="section-content" style="margin-top:-8px;">
    <div style="border:1px solid #332148;border-radius:16px;padding:16px 20px;background:#160b22;max-width:420px;">
        <div style="font-size:1.1rem;color:#aaa;margin-bottom:8px;">EASY COINS Wallet</div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:16px;">
            <div>
                <div style="font-size:2rem;font-weight:800;color:#fefefe;">
                    {{ user_points }}
                    <span style="font-size:0.9rem;color:#a3a3ff;font-weight:600;">coins</span>
                </div>
                <div style="font-size:0.95rem;color:#bbb;">
                    ≈ ₹{{ (user_points // 20) }} usable via coins<br>
                    <span style="color:#69ff91;">20 EASY COINS = ₹1</span>
                </div>
            </div>
            <div style="text-align:right;">
                <div style="font-size:0.9rem;color:#aaa;">Your Tier</div>
                <div style="font-weight:800;font-size:1.1rem;color:#ffd769;">
                    {{ user_tier }}
                </div>
                {% if next_tier_label %}
                <div style="font-size:0.85rem;color:#bbb;margin-top:4px;">
                    {{ coins_to_next }} coins to reach <span style="color:#a3a3ff;">{{ next_tier_label }}</span>
                </div>
                {% else %}
                <div style="font-size:0.85rem;color:#bbb;margin-top:4px;">
                    You are at the highest tier 🎉
                </div>
                {% endif %}
            </div>
        </div>
        <div style="margin-top:12px;">
            <div style="height:8px;border-radius:999px;background:#241534;overflow:hidden;">
                <div style="height:100%;width:{{ progress_percent }}%;background:linear-gradient(90deg,#6EE7F6,#A259FF);"></div>
            </div>
        </div>
        <div style="font-size:0.8rem;color:#777;margin-top:6px;">
            Earn EASY COINS on every successful payment. More coins → higher tier → more rewards.
        </div>
    </div>
    <button class="neon-btn" onclick="window.location.href='/tiers'">
    View Rewards & Tiers →
</button>

</div>

    </div>
    <!-- EASY COINS TIER EXPLANATION (UPGRADED) -->


      <div id="services" class="section-block">
        <div class="section-title">OUR SERVICES</div>
        <ul>
            <li>Upload PDF, JPG, DOC, XLS, and other formats with one click.</li>
            <li>Instant request processing and status updates.</li>
            <li>Secure online payment and instant confirmation.</li>
            <li>Time slot: Upload till <span style="color:#A259FF;font-weight:700;">10 PM</span>. Get prints at <span style="color:#A259FF;font-weight:700;">9 AM</span>. If the user is not available, we can provide it at <span style="color:#A259FF;font-weight:700;">11 AM</span> also.</li>
            <li>User-friendly dashboard for re-upload and payment history.</li>
        </ul>
    </div>

    <div id="delivery_payment_settings" class="section-block">
    <div class="section-title">UPLOAD DOCUMENT</div>
    <div class="section-content">
        Upload your document, choose print category, apply EASY COINS, and select delivery details.
    </div>

    <form method="POST" action="{{ url_for('upload_print') }}"
          enctype="multipart/form-data" novalidate>

        <!-- 1. DOCUMENT UPLOAD -->
        <div class="print-settings-block" style="margin-bottom: 35px;">
            <h4 style="margin-bottom: 15px;">1. Document Upload</h4>

            <label style="font-size:1.1rem;">Select File</label>
           <div class="form-group">
    <input type="file" name="file" class="fancy-input" required>
    <label class="fancy-label">Upload Document</label>
</div>

            <label style="font-size:1.1rem;">Select Category</label>
          <div class="form-group">
    <select name="category" id="category" class="fancy-select" required>
        onchange="this.classList.add('filled')">
        <option value="" disabled selected hidden></option>
        <option value="Normal Prints">Normal Prints</option>
        <option value="Color Prints">Color Prints</option>
        <option value="Poster">Poster</option>
    </select>
    <label class="fancy-label">Print Category</label>
</div>


            <label style="font-size:1.1rem;">Requirements / Poster Size</label>
           <div class="form-group">
    <textarea id="requirement" name="requirement" class="fancy-input" placeholder=" "></textarea>
    <label class="fancy-label">Requirements (Poster Size)</label>
</div>


            <label style="font-size:1.1rem;">Number of Pages</label>
            <div class="form-group">
    <input type="number" name="pages" id="pages" class="fancy-input" placeholder=" " required>
    <label class="fancy-label">Number of Pages</label>
</div>


            <div style="font-size:1.2rem;">
                Price per page:
                <span id="price_per_page_span" class="price-badge">—</span>
                &nbsp; Total:
                <span id="price_preview" class="price-badge">—</span>
                <br>
                Final after EASY COINS:
                <span id="final_price_preview" class="price-badge">—</span>
            </div>
        </div>

        <!-- 2. EASY COINS -->
        <div style="margin-top:20px;border-top:1px dashed #332148;padding-top:18px;">
            <h4 style="margin-bottom: 10px;">2. EASY COINS</h4>

            <div style="font-size:0.95rem;color:#bbb;margin-bottom:8px;">
                Available: <b>{{ user_points }}</b> coins (≈ ₹{{ (user_points // 20) }})
            </div>

            <input type="range" id="coins_slider"
                   min="0" max="{{ user_points }}" step="20" value="0"
                   style="width:100%;margin:10px 0;">

            <input type="hidden" id="coins_to_use_hidden" name="coins_to_use" value="0">

            <div style="font-size:0.95rem;color:#ccc;margin-top:4px;">
                Using: <b><span id="coins_used_span">0</span></b> coins |
                Discount: <b>₹<span id="coins_discount_span">0</span></b>
                <br>
                <span style="font-size:0.85rem;color:#888;">
                    Max discount allowed: ₹<span id="max_discount_span">0</span> (25% of order)
                </span>
            </div>
        </div>

        <!-- 3. DELIVERY -->
        <div class="print-settings-block" style="margin-top:30px;">
            <h4 style="margin-bottom: 12px;">3. Delivery Details</h4>

            <label>Delivery Location</label>
           <div class="form-group">
    <input type="text" name="delivery_location" class="fancy-input" placeholder=" " required>
    <label class="fancy-label">Delivery Location</label>
</div>

            <label>Select Delivery Slot</label>
           <div class="form-group">
    <select name="delivery_slot" class="fancy-select" required
        onchange="this.classList.add('filled')">
        <option value="" disabled selected hidden></option>
        <option value="8:00 - 9:00 a.m.">8:00 - 9:00 a.m.</option>
        <option value="11:00 - 11:15 a.m.">11:00 - 11:15 a.m.</option>
        <option value="1:15 - 2:15 p.m.">1:15 - 2:15 p.m.</option>
    </select>
    <label class="fancy-label">Delivery Slot</label>
</div>

        </div>

        <input type="hidden" id="order_amount_hidden"
               name="order_amount_hidden" value="{{ amount_default }}">

        <button type="submit" class="neon-btn">Upload & Confirm</button>

    </form>

    {% with messages = get_flashed_messages(with_categories=true, category_filter=["upload","default"]) %}
      {% if messages %}
        <ul class="flashes">
        {% for category, message in messages %}
            <li class="flash-{{ category }}">{{ message | safe }}</li>
        {% endfor %}
        </ul>
      {% endif %}
    {% endwith %}
</div>


    <div id="pricing" class="section-block">
        <div class="section-title">PRINT PRICING</div>
        <div class="section-content" style="border:2px solid #A259FF;background:#2A173A;border-radius:13px;padding:30px;max-width:480px;margin:38px auto 0 auto;">
            <p style='color:#ccc;font-size:1.4rem;font-weight:700;margin-bottom:15px;border-bottom:1px solid #332148;padding-bottom:15px;'>Normal Prints (tiered):</p>
            - 1–9 pages: <span style='color:#69ff91;font-weight:700;'>₹5</span> / page<br>
            - 10–20 pages: <span style='color:#69ff91;font-weight:700;'>₹4</span> / page<br>
            - Above 20 pages: <span style='color:#69ff91;font-weight:700;'>₹3</span> / page<br>
            <p style='color:#ccc;font-size:1.4rem;font-weight:700;margin-top:20px;margin-bottom:15px;border-bottom:1px solid #332148;padding-bottom:15px;'>Other:</p>
            - Color Prints: Fixed <span style='color:#A259FF;font-weight:700;'>₹10</span> / page<br>
            - Poster: <span style='color:#A259FF;font-weight:700;'>₹20</span> (Small) — <span style='color:#A259FF;font-weight:700;'>₹35</span> (Medium) — <span style='color:#A259FF;font-weight:700;'>₹50</span> (Large). Poster price is auto-derived from the requirement box content.
        </div>
    </div>
      <div id="payment" class="section-block" style="position:relative;">
        <div class="section-title">MAKE PAYMENT</div>
        <div class="section-content">
            Please pay securely online using Razorpay.<br>
            <b> Full Payment is accepted. Confirm your request after payment.</b>
        </div>
<button class="neon-btn" onclick="razorpayHandler('{{ order_id }}', '{{ name }}', '{{ amount }}')">
    Pay Now
</button>

    </div>

      <div id="suggestion" class="section-block">
        <div class="section-title">SUGGESTION & PRINT PREFERENCE</div>
        <form method="POST" action="{{ url_for('suggestion_box') }}">
            <label style="font-size:1.15rem;">Do you want print on:</label><br>
            <input type="radio" id="oneside" name="side_preference" value="One Side" required>
            <label for="oneside" style="font-size:1.12rem;margin-right:18px;">One Side</label>
            <input type="radio" id="bothside" name="side_preference" value="Both Sides">
            <label for="bothside" style="font-size:1.12rem;">Both Sides</label><br>
            <textarea name="suggestion" rows="2" placeholder="Any print suggestion? (leave blank for none)" style="margin-top:18px;"></textarea><br>
<button type="submit" class="neon-btn">Submit Preference</button>

        </form>
        {% with messages = get_flashed_messages(with_categories=true, category_filter=["suggestion"]) %}
          {% if messages %}
            <ul class="flashes">
            {% for category, message in messages %}
                <li class="flash-success">{{ message | safe }}</li>
            {% endfor %}
            </ul>
          {% endif %}
        {% endwith %}
    </div>


    {% if history and history|length > 0 %}
        <div style="
            width:100%;
            border-radius:14px;
            overflow:hidden;
            border:1px solid #39204c;">

            <table style="width:100%;border-collapse:collapse;">
                <thead style="background:#150b1f;color:#a279ff;font-size:1.2rem;">
                    <tr>
                        <th style="padding:12px;">Date</th>
                        <th>Pages</th>
                        <th>Category</th>
                        <th>Paid ₹</th>
                        <th>Coins Used</th>
                        <th>Coins Earned</th>
                        <th>Status</th>
                    </tr>
                </thead>
                <tbody style="font-size:1.1rem;color:#ddd;">
                {% for row in history %}
                    <tr style="background:#1c1129;">
                        <td style="padding:12px;">{{ row['uploaded_at'] }}</td>
                        <td>{{ row['pages'] }}</td>
                        <td>{{ row['category'] }}</td>
                        <td>₹{{ row['total_amount'] }}</td>
                        <td style="color:#ff8b8b;">{{ row['points_used'] }}</td>
                        <td style="color:#7bff95;">{{ row['points_earned'] }}</td>
                        <td>
                            {% if row['payment_status']=="PAID" %}
                                <span style="color:#69ff91;">PAID</span>
                            {% else %}
                                <span style="color:#ff6969;">PENDING</span>
                            {% endif %}
                        </td>
                    </tr>
                {% endfor %}
                </tbody>
            </table>
        </div>
    {% else %}
        <div style="color:#aaa;font-size:1.1rem;">
            No transactions yet. Your history will appear here after your first payment.
        </div>
    {% endif %}
</div>



</div>
<!-- COIN FLOATING ANIMATION -->
<style>
@keyframes coinFloat {
    0% { transform: translateY(0) scale(1); opacity: 1; }
    100% { transform: translateY(-120px) scale(1.4); opacity: 0; }
}
.coin-anim {
    position: fixed;
    left: 50%;
    bottom: 20px;
    color: #ffd86a;
    font-size: 1.6rem;
    font-weight: 900;
    pointer-events: none;
    animation: coinFloat 1.4s ease-out forwards;
    filter: drop-shadow(0 0 10px #ffd86a);
    z-index: 9999;
}
</style>

<script>
function triggerCoinAnimation(amount) {
    for (let i = 0; i < Math.min(amount, 10); i++) {
        setTimeout(() => {
            let coin = document.createElement('div');
            coin.className = 'coin-anim';
            coin.innerHTML = '🪙+' + amount;
            coin.style.left = (50 + (Math.random() * 20 - 10)) + '%';
            document.body.appendChild(coin);
            setTimeout(() => coin.remove(), 1500);
        }, i * 120);
    }
}

// Auto-trigger on Dashboard load if coins earned
{% if session.get("coins_last_earned") %}
    document.addEventListener("DOMContentLoaded", () => {
        triggerCoinAnimation({{ session.get("coins_last_earned") }});
    });
{% endif %}
</script>
<script>
function toggleMenu() {
    const drawer = document.getElementById("side-drawer");
    const overlay = document.getElementById("menu-overlay");
    const open = drawer.style.right === "0px";

    drawer.style.right = open ? "-320px" : "0px";
    overlay.style.display = open ? "none" : "block";
}
</script>
<script>
document.querySelectorAll("a").forEach(link => {
    link.addEventListener("click", e => {
        const href = link.getAttribute("href");
        if (href && href.startsWith("/")) {
            e.preventDefault();
            document.body.style.opacity = "0";
            setTimeout(() => {
                window.location.href = href;
            }, 220);
        }
    });
});
</script>
<div class="mobile-nav">
    <a href="/dashboard" class="active">
        <span>🏠</span>
        Home
    </a>
    <a href="/tiers">
        <span>⭐</span>
        Tier
    </a>
    <a href="/orders">
        <span>📄</span>
        Orders
    </a>
    <a href="/contact">
        <span>☎️</span>
        Contact
    </a>
</div>
<script>
const path = window.location.pathname;
document.querySelectorAll(".mobile-nav a").forEach(link => {
    if (link.getAttribute("href") === path) {
        link.classList.add("active");
    } else {
        link.classList.remove("active");
    }
});
</script>

<script>
if (sessionStorage.getItem("introPlayed")) {
    const intro = document.getElementById("intro-overlay");
    if (intro) intro.remove();
} else {
    sessionStorage.setItem("introPlayed", "yes");
}
</script>

<script>
document.addEventListener("DOMContentLoaded", () => {
    setTimeout(() => {
        const intro = document.getElementById("intro-overlay");
        if (intro) {
            intro.style.transition = "opacity 0.6s ease";
            intro.style.opacity = "0";
            setTimeout(() => intro.remove(), 600);
        }
    }, 1500);
});
</script>

<script>
document.addEventListener("DOMContentLoaded", () => {
    const overlay = document.getElementById("intro-overlay");
    const video = document.getElementById("intro-video");

    if (!overlay || !video) return;

    function removeIntro() {
        overlay.style.opacity = "0";
        setTimeout(() => {
            video.pause();
            video.removeAttribute("src");
            overlay.remove();
        }, 700);
    }

    // ✅ Normal case: video finishes
    video.addEventListener("ended", removeIntro);

    // ✅ Fallback: force remove after 4 seconds
    setTimeout(removeIntro, 4000);
});
</script>

</body>
</html>
"""

TIER_SYSTEM_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <title>Tier System – EASY PRINTS</title>
    <meta charset="UTF-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1"/>
    <style>{{ css }}</style>
</head>
<body>
<video id="bg-video" autoplay muted loop playsinline>
    <source src="{{ url_for('static', filename='bg.mp4') }}" type="video/mp4">
</video>
<div class="stars">
    <div class="stars-1"></div>
    <div class="stars-2"></div>
    <div class="stars-3"></div>
</div>

<nav class="navbar">
    <span class="navbar-logo">EASY <span>PRINTS</span></span>

    <ul>
        <li><a href="{{ url_for('dashboard') }}">Dashboard</a></li>
        <li><a href="{{ url_for('logout') }}">Logout</a></li>
    </ul>
</nav>

<div class="main-container">
    {{ tier_content | safe }}
</div>

<script>
document.addEventListener("DOMContentLoaded", () => {
    const intro = document.getElementById("intro-overlay");
    if (!intro) return;

    // play GIF, then remove completely
    setTimeout(() => {
        intro.style.opacity = "0";

        setTimeout(() => {
            intro.remove();   // ✅ THIS STOPS THE GIF
        }, 600);

    }, 3000); // change this to your GIF length (ms)
});
</script>
<script>
document.querySelector('input[name="file"]').addEventListener('change', function () {
    const pagesInput = document.getElementById("pages");
    if (this.files.length && this.files[0].name.toLowerCase().endsWith(".pdf")) {
        pagesInput.value = "Auto-detected";
        pagesInput.disabled = true;
    } else {
        pagesInput.disabled = false;
        pagesInput.value = "";
    }
});
</script>

</body>
</html>
"""
TIER_SYSTEM_CONTENT = """
<div class="section-block">
    <div class="section-title">Tier Progress</div>
    <p>Current Tier: <b>{{ user_tier }}</b></p>
    <p>Total Coins: <b>{{ user_points }}</b></p>
    {% if next_tier_label %}
        <p>{{ coins_to_next }} coins to reach {{ next_tier_label }}</p>
    {% else %}
        <p>You are at the highest tier.</p>
    {% endif %}
</div>

<script>
    document.addEventListener("DOMContentLoaded", function () {
        const amount = {{ session.get("order_amount_rupees", 0) }};
        const payBtn = document.getElementById("payBtn");

        if (amount > 0) {
            payBtn.disabled = false;
        }
    });
</script>
"""



# ------------------- Routes (mostly unchanged) -------------------

@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        uid = request.form.get("uid")
        password = request.form.get("password")
        if not is_valid_uid(uid):
            flash("Please enter a valid 8-digit college UID (numbers only)", "danger")
            return render_template_string(LOGIN_HTML, css=CSS_STYLES)
        if not password:
            flash("Please enter your password.", "danger")
            return render_template_string(LOGIN_HTML, css=CSS_STYLES)
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
        if not user:
            flash("UID not registered. Please sign up first.", "danger")
            session["pending_uid"] = uid
            return redirect(url_for("signup"))
        if not check_password_hash(user["password_hash"], password):
            flash("Incorrect password. Please try again.", "danger")
            return render_template_string(LOGIN_HTML, css=CSS_STYLES)
        session["user"] = uid
        session["name"] = user["name"]
        flash("Login successful!", "success")
        return redirect(url_for("dashboard"))
    return render_template_string(LOGIN_HTML, css=CSS_STYLES)

@app.route("/signup", methods=["GET", "POST"])
def signup():
    uid = session.get("pending_uid")

    if request.method == "POST":
        uid_form = request.form.get("uid")
        name = request.form.get("name", "").strip()
        department = request.form.get("department", "").strip()
        college = request.form.get("college", "").strip()
        password = request.form.get("password")
        confirm_password = request.form.get("confirm_password")

        # decide final UID
        if uid is not None:
            uid_real = uid
        else:
            uid_real = uid_form
            if not is_valid_uid(uid_real):
                flash("Please enter a valid 8-digit UID (digits only)", "danger")
                return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=None)

        # validations
        if not college:
            flash("Please select your college.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        if not name:
            flash("Please enter your name.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        if not department:
            flash("Please enter your department.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        if not password:
            flash("Please enter a password.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        # normalize text
        name = name.title()
        department = department.title()
        college = college.title()

        password_hash = generate_password_hash(password)
        db = get_db()

        try:
            db.execute(
                "INSERT INTO users (uid, name, department, password_hash, college) "
                "VALUES (?, ?, ?, ?, ?)",
                (uid_real, name, department, password_hash, college)
            )
            db.commit()
        except sqlite3.IntegrityError:
            flash("This UID is already registered.", "danger")
            return render_template_string(SIGNUP_HTML, css=CSS_STYLES, uid=uid_real)

        session["user"] = uid_real
        session["name"] = name
        session.pop("pending_uid", None)
        flash("Registration successful!", "success")
        return redirect(url_for("dashboard"))

    return render_template_string(
        SIGNUP_HTML,
        css=CSS_STYLES,
        uid=uid if uid is not None else None
    )
@app.route("/signup_direct", methods=["GET", "POST"])
def signup_direct():
    return redirect(url_for("signup"))

@app.route("/dashboard", methods=["GET"])
def dashboard():
    if "user" not in session:
        return redirect(url_for("login"))
    name = session.get("name", "User")

    history = []
    db = get_db()
    user_row = db.execute("SELECT * FROM users WHERE uid = ?", (session['user'],)).fetchone()
    session.pop("coins_last_earned", None)


    user_points = 0  # EASY COINS balance
    user_tier = "Blue"
    if user_row is not None:
        try:
            user_points = int(user_row["points"] or 0)
        except Exception:
            user_points = 0
        user_tier = user_row["tier"] or "Blue"

    # ✅ Progress towards next tier (Flipkart style)
    next_tier_label = None
    coins_to_next = 0
    progress_percent = 0

    if user_points >= 5000:
        # Already Gold
        next_tier_label = None
        coins_to_next = 0
        progress_percent = 100
    elif user_points >= 1000:
        next_tier_label = "Gold"
        threshold_current = 1000
        threshold_next = 5000
        coins_to_next = max(0, threshold_next - user_points)
        progress_percent = int(((user_points - threshold_current) / (threshold_next - threshold_current)) * 100)
    else:
        next_tier_label = "Silver"
        threshold_current = 0
        threshold_next = 1000
        coins_to_next = max(0, threshold_next - user_points)
        progress_percent = int((user_points / threshold_next) * 100)
    if razorpay_client is None:
        flash("Payment system temporarily unavailable.", "danger")
        return redirect(url_for("dashboard"))

    # amount for Razorpay
    amount_rupees = session.pop("order_amount_rupees", None)
    if amount_rupees is None:
        amount_rupees = 500
    amount_paise = int(amount_rupees * 100)
    order = razorpay_client.order.create(dict(amount=amount_paise, currency='INR', payment_capture=1))
    order_id = order['id']
    history = db.execute("""
    SELECT uploaded_at, pages, category, total_amount,
           points_used, points_earned, payment_status
    FROM prints
    WHERE uid = ?
    ORDER BY id DESC
    LIMIT 10
""", (session['user'],)).fetchall()


    return render_template_string(
        DASHBOARD_HTML,
        name=name,
        css=CSS_STYLES,
        razorpay_key_id=RAZORPAY_KEY_ID,
        order_id=order_id,
        amount=amount_paise,
        user_points=user_points,          # EASY COINS
        user_tier=user_tier,              # tier
        coins_to_next=coins_to_next,
        progress_percent=progress_percent,
        next_tier_label=next_tier_label,
        amount_default=amount_rupees
    )

@app.route("/tiers")
def tiers_page():
    if "user" not in session:
        return redirect(url_for("login"))

    db = get_db()
    u = db.execute("SELECT points, tier FROM users WHERE uid = ?", (session["user"],)).fetchone()

    return render_template_string("""
    <html><head><style>{{ css }}</style></head>
    <body>
    <div class="main-container">
        <div class="section-block">
            <div class="section-title">Tier System</div>
            <p>Your Tier: <b>{{ tier }}</b></p>
            <p>Total Coins: <b>{{ points }}</b></p>
            <a href="{{ url_for('dashboard') }}">← Back to Dashboard</a>
        </div>
    </div>
    </body></html>
    """, css=CSS_STYLES, tier=u["tier"], points=u["points"])

@app.route("/orders")
def orders_page():
    if "user" not in session:
        return redirect(url_for("login"))

    db = get_db()
    history = db.execute("""
        SELECT uploaded_at, category, total_amount, payment_status
        FROM prints WHERE uid = ?
        ORDER BY id DESC
    """, (session["user"],)).fetchall()

    return render_template_string("""
    <html><head><style>{{ css }}</style></head>
    <body>
    <div class="main-container">
        <div class="section-block">
            <div class="section-title">Order History</div>
            {% for h in history %}
                <p>{{ h['uploaded_at'] }} | {{ h['category'] }} | ₹{{ h['total_amount'] }} | {{ h['payment_status'] }}</p>
            {% endfor %}
            <a href="{{ url_for('dashboard') }}">← Back to Dashboard</a>
        </div>
    </div>
    </body></html>
    """, css=CSS_STYLES, history=history)

@app.route("/contact")
def contact_page():
    if "user" not in session:
        return redirect(url_for("login"))

    return render_template_string("""
    <html><head><style>{{ css }}</style></head>
    <body>
    <div class="main-container">
        <div class="section-block">
            <div class="section-title">Contact Us</div>
            <p>Email: <b>aryankajne123@gmail.com</b></p>
            <p>Email: <b>tiwariarpit672@gmail.com</b></p>
            <a href="{{ url_for('dashboard') }}">← Back to Dashboard</a>
        </div>
    </div>
    </body></html>
    """, css=CSS_STYLES)

@app.route("/upload_print", methods=["POST"])
def upload_print():
    if "user" not in session:
        return redirect(url_for("login"))

    file = request.files.get("file")
    pages = request.form.get("pages")
    category = request.form.get("category")
    requirement_text = request.form.get("requirement", "").strip()
    delivery_location = request.form.get("delivery_location", "").strip()
    delivery_slot = request.form.get("delivery_slot")
    coins_to_use_raw = request.form.get("coins_to_use", "0")  # from slider

    if not file or not pages or not category or not delivery_location or not delivery_slot:
        flash("Fill all document details, category, and delivery options before confirming.", "upload")
        return redirect(url_for("dashboard") + "#delivery_payment_settings")

    try:
        pages_int = int(pages)
        if pages_int < 1 or pages_int > 500:
            raise ValueError
    except ValueError:
        flash("Please enter a valid number of pages between 1 and 500.", "upload")
        return redirect(url_for("dashboard") + "#delivery_payment_settings")

    filename = secure_filename(file.filename)
    if not filename:
        flash("Invalid file name.", "upload")
        return redirect(url_for("dashboard") + "#delivery_payment_settings")
    save_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    file.save(save_path)

    # Pricing
    price_per_page = compute_price_per_page(pages_int, category, requirement_text)
    total_amount = pages_int * price_per_page  # before coins

    db = get_db()
    user_row = db.execute("SELECT * FROM users WHERE uid = ?", (session['user'],)).fetchone()
    user_points = int(user_row["points"] or 0) if user_row else 0

    # EASY COINS redemption rules:
    # - 20 coins = ₹1
    # - max 25% of total via coins
    try:
        coins_requested = int(coins_to_use_raw)
    except ValueError:
        coins_requested = 0

    if coins_requested < 0:
        coins_requested = 0

    max_discount_rupees_by_order = int(total_amount * 0.25)
    max_coins_by_order = max_discount_rupees_by_order * 20
    max_allowed_coins = min(user_points, max_coins_by_order)

    if coins_requested > max_allowed_coins:
        coins_requested = max_allowed_coins

    discount_rupees = coins_requested // 20
    final_amount = total_amount - discount_rupees
    if final_amount < 0:
        final_amount = 0

    points_used = coins_requested
    points_earned = 0  # will be filled after payment

    # ✅ DO NOT update user points here. Only save order & amount.
    db.execute(
    """INSERT INTO prints
       (uid, filename, pages, category, delivery_location, delivery_slot,
        price_per_page, total_amount, discount_rupees, points_used,
        points_earned, requirement_text, payment_status)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",

        session['user'], filename, pages_int, category,
        delivery_location, delivery_slot , final_amount, discount_rupees,
        points_used, points_earned, requirement_text,
)
    db.commit()

    # Set amount in session for Razorpay amount (in rupees)
    session["order_amount_rupees"] = final_amount

    flash(
        f"Order confirmed! Pages: {pages_int}, Category: {category}. "
        f"Base: ₹{total_amount} - EASY COINS Discount: ₹{discount_rupees} = "
        f"<b>Amount: ₹{final_amount}</b>.",
        "upload"
    )
    flash(
        "Now complete payment in the 'MAKE PAYMENT' section. EASY COINS will be updated after successful payment.",
        "upload"
    )
    return redirect(url_for("dashboard") + "#payment")


@app.route("/suggestion_box", methods=["POST"])
def suggestion_box():
    if "user" not in session:
        return redirect(url_for("login"))

    side_preference = request.form.get("side_preference")
    suggestion = request.form.get("suggestion", "").strip()

    if not side_preference:
        flash("Please select a print side preference (One Side or Both Sides).", "danger")
        return redirect(url_for("dashboard") + "#suggestion")

    db = get_db()
    db.execute("INSERT INTO suggestions (uid, side_preference, suggestion) VALUES (?, ?, ?)",
               (session['user'], side_preference, suggestion))
    db.commit()

    flash("Thank you! Your preference and suggestion have been submitted successfully.", "suggestion")
    return redirect(url_for("dashboard") + "#suggestion")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))

def tier_multiplier(tier: str) -> float:
    if tier == "Gold":
        return 1.5
    if tier == "Silver":
        return 1.25
    return 1.0  # Blue / default


def tier_from_coins(coins: int) -> str:
    if coins >= 5000:
        return "Gold"
    if coins >= 1000:
        return "Silver"
    return "Blue"


@app.route("/payment_success")
def payment_success():
    if "user" not in session:
        flash("Session expired. Please log in again.", "danger")
        return redirect(url_for("login"))

    payment_id = request.args.get("payment_id")
    order_id = request.args.get("order_id")

    db = get_db()
    uid = session["user"]

    # Get latest pending print order for this user
    order_row = db.execute(
        "SELECT * FROM prints WHERE uid = ? AND (payment_status IS NULL OR payment_status != 'PAID') "
        "ORDER BY id DESC LIMIT 1",
        (uid,)
    ).fetchone()

    if order_row is None:
        flash("No pending print order found to attach this payment.", "danger")
        return redirect(url_for("dashboard"))

    final_amount = int(order_row["total_amount"] or 0)
    points_used = int(order_row["points_used"] or 0)

    user_row = db.execute("SELECT * FROM users WHERE uid = ?", (uid,)).fetchone()
    if user_row is None:
        flash("User not found.", "danger")
        return redirect(url_for("login"))

    current_coins = int(user_row["points"] or 0)
    current_tier = user_row["tier"] or "Blue"

    # Ensure not overdrawing EASY COINS
    if points_used > current_coins:
        points_used = current_coins

    # Earning rule: 5% of final_amount, multiplied by tier multiplier
    base_coins = int(final_amount * 0.05)
    earned = int(base_coins * tier_multiplier(current_tier))

    new_balance = current_coins - points_used + earned
    if new_balance < 0:
        new_balance = 0

    new_tier = tier_from_coins(new_balance)

    # Update user wallet & tier
    db.execute(
        "UPDATE users SET points = ?, tier = ? WHERE uid = ?",
        (new_balance, new_tier, uid)
    )

    # Update this print order
    db.execute(
        "UPDATE prints SET points_used = ?, points_earned = ?, payment_status = 'PAID' WHERE id = ?",
        (points_used, earned, order_row["id"])
    )
    db.commit()
    session["coins_last_earned"] = earned

    flash(
        f"Payment successful! EASY COINS updated. Used: {points_used}, Earned: {earned}. "
        f"New balance: {new_balance} (Tier: {new_tier}).",
        "success"
    )
    return redirect(url_for("dashboard"))
init_db()

if __name__ == "__main__":
    app.run(debug=False)