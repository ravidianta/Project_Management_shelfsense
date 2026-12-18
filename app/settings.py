"""Settings stored in the DB (item catalogue, detection threshold) and the single admin login."""
import base64, hashlib, hmac, json, os, secrets, time
from .db import Setting

# Items the AI model looks for. key = name used in planograms and alerts, prompt = text the model searches for.
DEFAULT_CATALOG = [
    {"key": "banana", "prompt": "banana", "icon": "🍌"},
    {"key": "apple", "prompt": "apple", "icon": "🍎"},
    {"key": "orange", "prompt": "orange", "icon": "🍊"},
    {"key": "pringles", "prompt": "pringles chips can", "icon": "🥫"},
    {"key": "water_bottle", "prompt": "plastic water bottle", "icon": "💧"},
    {"key": "soda_can", "prompt": "soda can", "icon": "🥤"},
    {"key": "cereal_box", "prompt": "cereal box", "icon": "🥣"},
    {"key": "milk_carton", "prompt": "milk carton", "icon": "🥛"},
    {"key": "coffee_bag", "prompt": "coffee bag", "icon": "☕"},
    {"key": "chips_bag", "prompt": "bag of chips", "icon": "🍟"},
]
# Generic prompts that soak up products that are NOT in the catalogue; they are reported as "unknown" (occupied, not misplaced).
OTHER_PROMPTS = ["bottle", "jar", "box", "bag", "packaged product"]
DEFAULTS = {"catalog": DEFAULT_CATALOG, "conf": 0.15, "imgsz": 1280}

def get(s, key):
    row = s.get(Setting, key)
    return json.loads(row.value) if row else DEFAULTS.get(key)

def put(s, key, value):
    row = s.get(Setting, key)
    if row: row.value = json.dumps(value)
    else: s.add(Setting(key=key, value=json.dumps(value)))

def catalog(s):
    return get(s, "catalog")

# ---------- single admin account ----------
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
DEFAULT_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
SESSION_HOURS = 12

def _hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 100_000).hex()

def _secret(s):
    sec = get(s, "secret")
    if not sec:
        sec = secrets.token_hex(32); put(s, "secret", sec); s.commit()
    return sec.encode()

def check_password(s, user, pw):
    if not hmac.compare_digest(user.strip().lower(), ADMIN_USER):
        return False
    stored = get(s, "password")
    if not stored:
        return hmac.compare_digest(pw, DEFAULT_PASSWORD)
    salt, h = stored.split("$")
    return hmac.compare_digest(_hash(pw, bytes.fromhex(salt)), h)

def set_password(s, pw):
    salt = secrets.token_bytes(16)
    put(s, "password", f"{salt.hex()}${_hash(pw, salt)}")

def make_token(s, hours=SESSION_HOURS):
    body = f"{ADMIN_USER}|{int(time.time() + hours * 3600)}"
    sig = hmac.new(_secret(s), body.encode(), "sha256").hexdigest()
    return base64.urlsafe_b64encode(f"{body}|{sig}".encode()).decode()

def check_token(s, token):
    try:
        user, exp, sig = base64.urlsafe_b64decode(token.encode()).decode().split("|")
    except Exception:
        return False
    good = hmac.new(_secret(s), f"{user}|{exp}".encode(), "sha256").hexdigest()
    return hmac.compare_digest(sig, good) and int(exp) > time.time()
