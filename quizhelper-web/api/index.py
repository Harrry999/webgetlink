import base64
import hashlib
import hmac
import io
import os
import secrets
import time
import urllib.parse
from contextlib import contextmanager

import httpx
import psycopg2
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from PIL import Image, ImageStat
from psycopg2.extras import RealDictCursor

from api.pages import (
    render_error_page,
    render_home_page,
    render_select_provider_page,
    render_step2_page,
    render_verify_page,
)

app = FastAPI(title="QuizHelper Backend")

# ================= CẤU HÌNH TỪ BIẾN MÔI TRƯỜNG =================
APP_NAME = os.getenv("APP_NAME", "QuizHelper")
BASE_URL = os.getenv("BASE_URL", "").rstrip("/")
DATABASE_URL = os.getenv("DATABASE_URL", "")
SECRET_KEY = os.getenv("SECRET_KEY", "doi-chuoi-nay-thanh-64-ky-tu-ngau-nhien")

# Link tải APK & Nhóm (cài sau trên Vercel)
APK_DOWNLOAD_URL = os.getenv("APK_DOWNLOAD_URL", "")
GROUP_URL = os.getenv("GROUP_URL", "")
GUIDE_URL = os.getenv("GUIDE_URL", "")

# Cấu hình AI (nhiều key cách nhau bởi dấu phẩy)
AI_API_KEYS = [k.strip() for k in os.getenv("AI_API_KEYS", "").split(",") if k.strip()]
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Cấu hình Link Traffic
LAYMA_TOKEN = os.getenv("LAYMA_TOKEN", "")
LINK4M_TOKEN = os.getenv("LINK4M_TOKEN", "")
LAYMA_FALLBACK_URL = os.getenv("LAYMA_FALLBACK_URL", "https://google.com")

# Cloudflare Turnstile
TURNSTILE_SITE_KEY = os.getenv("TURNSTILE_SITE_KEY", "")
TURNSTILE_SECRET_KEY = os.getenv("TURNSTILE_SECRET_KEY", "")

# Thông số vận hành (chỉnh được trên Vercel mà không cần sửa code)
INITIAL_CREDITS = int(os.getenv("INITIAL_CREDITS", "4"))
REWARD_CREDITS = int(os.getenv("REWARD_CREDITS", "10"))
SOLVE_COST = int(os.getenv("SOLVE_COST", "2"))
MIN_WAIT_SECONDS = int(os.getenv("MIN_WAIT_SECONDS", "55"))
CODE_EXPIRE_SECONDS = int(os.getenv("CODE_EXPIRE_SECONDS", "300"))
MAX_CODES_PER_IP_DAY = int(os.getenv("MAX_CODES_PER_IP_DAY", "5"))

COOKIE_NAME = "qh_session"
_db_ready = False
_key_cursor = 0


# ================= TIỆN ÍCH DATABASE (NEON POSTGRES) =================
def _normalize_db_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


@contextmanager
def get_db():
    if not DATABASE_URL:
        raise RuntimeError("Thiếu biến môi trường DATABASE_URL")
    conn = psycopg2.connect(_normalize_db_url(DATABASE_URL), cursor_factory=RealDictCursor)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ensure_tables():
    global _db_ready
    if _db_ready:
        return
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    uid TEXT PRIMARY KEY,
                    credits INTEGER NOT NULL DEFAULT 4,
                    created_at BIGINT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS link_sessions (
                    session_id TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    step INTEGER NOT NULL DEFAULT 1,
                    sig_1 TEXT,
                    sig_2 TEXT,
                    sig_1_used BOOLEAN NOT NULL DEFAULT FALSE,
                    sig_2_used BOOLEAN NOT NULL DEFAULT FALSE,
                    t1 BIGINT NOT NULL,
                    t2 BIGINT,
                    ip TEXT,
                    completed BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at BIGINT NOT NULL
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS redeem_codes (
                    code TEXT PRIMARY KEY,
                    uid TEXT NOT NULL,
                    ip TEXT,
                    expires_at BIGINT NOT NULL,
                    used BOOLEAN NOT NULL DEFAULT FALSE,
                    created_at BIGINT NOT NULL
                );
                """
            )
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_redeem_ip_time ON redeem_codes (ip, created_at);"
            )
    _db_ready = True


# ================= TIỆN ÍCH BẢO MẬT & REQUEST =================
def get_base_url(request: Request) -> str:
    if BASE_URL:
        return BASE_URL
    return str(request.base_url).rstrip("/")


def get_client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "0.0.0.0"


def sign_cookie(session_id: str) -> str:
    sig = hmac.new(SECRET_KEY.encode(), session_id.encode(), hashlib.sha256).hexdigest()
    return f"{session_id}.{sig}"


def verify_cookie(raw_cookie: str | None) -> str | None:
    if not raw_cookie or "." not in raw_cookie:
        return None
    session_id, sig = raw_cookie.rsplit(".", 1)
    expected = hmac.new(SECRET_KEY.encode(), session_id.encode(), hashlib.sha256).hexdigest()
    if hmac.compare_digest(sig, expected):
        return session_id
    return None


def random_sig() -> str:
    return secrets.token_urlsafe(24)


def random_code(length: int = 8) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def clean_uid(uid: str) -> str:
    uid = (uid or "").strip()
    if not uid or len(uid) > 128:
        return ""
    return uid


# ================= GỌI API RÚT GỌN LINK TRAFFIC =================
async def create_short_link(provider: str, target_url: str) -> str:
    async with httpx.AsyncClient(timeout=15.0) as client:
        if provider == "layma":
            if not LAYMA_TOKEN:
                raise RuntimeError("Chưa cấu hình LAYMA_TOKEN")
            fallback = LAYMA_FALLBACK_URL or target_url
            res = await client.get(
                "https://api.layma.net/api/admin/shortlink/quicklink",
                params={
                    "tokenUser": LAYMA_TOKEN,
                    "format": "json",
                    "url": target_url,
                    "link_du_phong": fallback,
                },
            )
            data = res.json()
            short = (
                data.get("shortenedUrl")
                or data.get("shortUrl")
                or data.get("url")
                or data.get("link")
                or (data.get("data") or {}).get("shortenedUrl")
                or (data.get("data") or {}).get("url")
            )
            if not short:
                raise RuntimeError(f"Layma trả lỗi: {data}")
            return short

        if provider == "link4m":
            if not LINK4M_TOKEN:
                raise RuntimeError("Chưa cấu hình LINK4M_TOKEN")
            res = await client.get(
                "https://link4m.co/api-shorten/v2",
                params={"api": LINK4M_TOKEN, "url": target_url},
            )
            data = res.json()
            if data.get("status") != "success" or not data.get("shortenedUrl"):
                raise RuntimeError(f"Link4m trả lỗi: {data.get('message', data)}")
            return data["shortenedUrl"]

        raise RuntimeError("Nhà cung cấp link không hợp lệ")


# ================= KIỂM TRA ẢNH & GỌI AI ĐA NỀN TẢNG =================
def validate_and_compress_image(raw_bytes: bytes) -> tuple[bool, bytes, str]:
    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img = img.convert("RGB")
    except Exception:
        return False, b"", "File ảnh không hợp lệ."

    # Kiểm tra nhanh ảnh tối đen hoàn toàn (FLAG_SECURE chặn chụp màn hình)
    gray = img.convert("L").resize((64, 64))
    stat = ImageStat.Stat(gray)
    mean_brightness = stat.mean[0]
    max_pixel = stat.extrema[0][1]
    if max_pixel < 15 or mean_brightness < 4.0:
        return (
            False,
            b"",
            "Màn hình bị chặn chụp (FLAG_SECURE) nên ảnh bị đen, không trừ Credit.",
        )

    # Thu nhỏ nếu bề ngang > 1080px để gửi siêu nhanh
    max_w = 1080
    if img.width > max_w:
        ratio = max_w / float(img.width)
        img = img.resize((max_w, int(img.height * ratio)), Image.Resampling.LANCZOS)

    out = io.BytesIO()
    img.save(out, format="JPEG", quality=80, optimize=True)
    return True, out.getvalue(), ""


async def call_ai_with_rotation(jpeg_bytes: bytes) -> str:
    global _key_cursor
    if not AI_API_KEYS:
        raise RuntimeError("Server chưa cấu hình AI_API_KEYS.")

    b64_img = base64.b64encode(jpeg_bytes).decode("utf-8")
    prompt_text = (
        "Hãy đọc câu hỏi trong ảnh và giải bằng tiếng Việt thật ngắn gọn, chính xác:\n"
        "- Nếu là trắc nghiệm: ghi rõ đáp án đúng (A/B/C/D hoặc nội dung) ngay dòng đầu tiên, "
        "sau đó giải thích ngắn 2-3 dòng.\n"
        "- Nếu là tự luận/tính toán: đưa kết quả cuối cùng trước, tóm tắt các bước chính.\n"
        "- Nếu ảnh mờ không đọc được chữ thì báo rõ."
    )

    total = len(AI_API_KEYS)
    start_idx = _key_cursor % total
    _key_cursor = (_key_cursor + 1) % total

    last_error = "Không kết nối được AI"

    async with httpx.AsyncClient(timeout=45.0) as client:
        for offset in range(total):
            key = AI_API_KEYS[(start_idx + offset) % total]
            try:
                # 1. Key AIza (Google AI Studio) hoặc AQ. (Vertex AI Express)
                if key.startswith("AIza") or key.startswith("AQ."):
                    if key.startswith("AQ."):
                        url = f"https://aiplatform.googleapis.com/v1/publishers/google/models/{GEMINI_MODEL}:generateContent"
                    else:
                        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"

                    payload = {
                        "contents": [
                            {
                                "role": "user",
                                "parts": [
                                    {"text": prompt_text},
                                    {
                                        "inlineData": {
                                            "mimeType": "image/jpeg",
                                            "data": b64_img,
                                        }
                                    },
                                ],
                            }
                        ],
                        "generationConfig": {"temperature": 0.2},
                    }
                    res = await client.post(url, params={"key": key}, json=payload)
                    if res.status_code == 200:
                        data = res.json()
                        text = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [{}])[0]
                            .get("text", "")
                            .strip()
                        )
                        if text:
                            return text
                        last_error = "AI trả về kết quả rỗng"
                    else:
                        last_error = f"HTTP {res.status_code}: {res.text[:160]}"

                # 2. Key OpenAI / OpenRouter / Groq (chuẩn OpenAI Chat Completions)
                else:
                    url = f"{OPENAI_BASE_URL}/chat/completions"
                    headers = {
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    }
                    payload = {
                        "model": OPENAI_MODEL,
                        "temperature": 0.2,
                        "messages": [
                            {
                                "role": "user",
                                "content": [
                                    {"type": "text", "text": prompt_text},
                                    {
                                        "type": "image_url",
                                        "image_url": {
                                            "url": f"data:image/jpeg;base64,{b64_img}"
                                        },
                                    },
                                ],
                            }
                        ],
                    }
                    res = await client.post(url, headers=headers, json=payload)
                    if res.status_code == 200:
                        data = res.json()
                        text = (
                            data.get("choices", [{}])[0]
                            .get("message", {})
                            .get("content", "")
                            .strip()
                        )
                        if text:
                            return text
                        last_error = "AI trả về kết quả rỗng"
                    else:
                        last_error = f"HTTP {res.status_code}: {res.text[:160]}"

            except Exception as e:
                last_error = str(e)

    raise RuntimeError(f"Tất cả key AI đều bận hoặc lỗi ({last_error})")


# ================= ROUTES WEB & CHỐNG BYPASS =================
@app.get("/", response_class=HTMLResponse)
async def home():
    return render_home_page(APP_NAME, APK_DOWNLOAD_URL, GROUP_URL, GUIDE_URL)


@app.get("/get-credit", response_class=HTMLResponse)
async def get_credit_page(uid: str = ""):
    ensure_tables()
    uid = clean_uid(uid)
    if not uid:
        return render_error_page(
            APP_NAME,
            "Thiếu mã thiết bị",
            "Vui lòng mở trang này bằng nút 'Lấy thêm Credit' ở trong ứng dụng QuizHelper.",
            "/",
        )
    return render_select_provider_page(
        APP_NAME,
        uid=uid,
        reward_credits=REWARD_CREDITS,
        has_layma=bool(LAYMA_TOKEN),
        has_link4m=bool(LINK4M_TOKEN),
        apk_url=APK_DOWNLOAD_URL,
        group_url=GROUP_URL,
    )


@app.get("/start")
async def start_bypass(request: Request, uid: str = "", provider: str = ""):
    ensure_tables()
    uid = clean_uid(uid)
    if not uid or provider not in ("layma", "link4m"):
        return HTMLResponse(
            render_error_page(APP_NAME, "Yêu cầu không hợp lệ", "Thiếu mã máy hoặc sai nhà cung cấp.", "/"),
            status_code=400,
        )

    now = int(time.time())
    session_id = secrets.token_hex(16)
    sig_1 = random_sig()
    ip = get_client_ip(request)
    base = get_base_url(request)

    callback_url = f"{base}/step2?sig={urllib.parse.quote(sig_1)}"
    try:
        short_url = await create_short_link(provider, callback_url)
    except Exception as e:
        return HTMLResponse(
            render_error_page(APP_NAME, "Lỗi tạo link vượt", str(e), f"/get-credit?uid={urllib.parse.quote(uid)}"),
            status_code=500,
        )

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO link_sessions (session_id, uid, provider, step, sig_1, t1, ip, created_at)
                VALUES (%s, %s, %s, 1, %s, %s, %s, %s)
                """,
                (session_id, uid, provider, sig_1, now, ip, now),
            )

    resp = RedirectResponse(url=short_url, status_code=302)
    resp.set_cookie(
        key=COOKIE_NAME,
        value=sign_cookie(session_id),
        httponly=True,
        samesite="lax",
        secure=base.startswith("https://"),
        max_age=3600,
    )
    return resp


@app.get("/step2", response_class=HTMLResponse)
async def step2_callback(request: Request, sig: str = ""):
    ensure_tables()
    session_id = verify_cookie(request.cookies.get(COOKIE_NAME))
    if not session_id or not sig:
        return HTMLResponse(
            render_error_page(APP_NAME, "Phiên không hợp lệ", "Không tìm thấy phiên làm việc. Vui lòng mở lại từ trong app."),
            status_code=403,
        )

    now = int(time.time())
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM link_sessions WHERE session_id = %s", (session_id,))
            sess = cur.fetchone()

            if not sess or sess["completed"] or sess["step"] != 1:
                return HTMLResponse(
                    render_error_page(APP_NAME, "Phiên đã hết hạn", "Link này đã được sử dụng hoặc hết hạn."),
                    status_code=403,
                )

            if sess["sig_1_used"] or not hmac.compare_digest(sess["sig_1"] or "", sig):
                cur.execute("UPDATE link_sessions SET completed = TRUE WHERE session_id = %s", (session_id,))
                return HTMLResponse(
                    render_error_page(APP_NAME, "Sai chữ ký bảo mật", "Chữ ký Link 1 không hợp lệ. Vui lòng làm lại từ đầu."),
                    status_code=403,
                )

            elapsed = now - sess["t1"]
            if elapsed < MIN_WAIT_SECONDS:
                cur.execute("UPDATE link_sessions SET completed = TRUE WHERE session_id = %s", (session_id,))
                return HTMLResponse(
                    render_error_page(
                        APP_NAME,
                        "Phát hiện Tool Bypass!",
                        f"Bạn vượt Link 1 quá nhanh ({elapsed}s < {MIN_WAIT_SECONDS}s). Vui lòng vượt bằng tay từ đầu.",
                        f"/get-credit?uid={urllib.parse.quote(sess['uid'])}",
                    ),
                    status_code=403,
                )

            provider_label = "Layma.net" if sess["provider"] == "layma" else "Link4m.com"
            return render_step2_page(APP_NAME, sig, provider_label)


@app.get("/go-step2")
async def go_to_link2(request: Request, sig: str = ""):
    ensure_tables()
    session_id = verify_cookie(request.cookies.get(COOKIE_NAME))
    if not session_id or not sig:
        return HTMLResponse(
            render_error_page(APP_NAME, "Phiên không hợp lệ", "Vui lòng mở lại từ app."),
            status_code=403,
        )

    now = int(time.time())
    base = get_base_url(request)

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM link_sessions WHERE session_id = %s", (session_id,))
            sess = cur.fetchone()
            if (
                not sess
                or sess["completed"]
                or sess["step"] != 1
                or sess["sig_1_used"]
                or not hmac.compare_digest(sess["sig_1"] or "", sig)
            ):
                return HTMLResponse(
                    render_error_page(APP_NAME, "Phiên hết hạn", "Link 1 không còn hợp lệ, vui lòng làm lại từ đầu."),
                    status_code=403,
                )

            sig_2 = random_sig()
            callback_url = f"{base}/verify?sig={urllib.parse.quote(sig_2)}"
            try:
                short_url = await create_short_link(sess["provider"], callback_url)
            except Exception as e:
                return HTMLResponse(
                    render_error_page(APP_NAME, "Lỗi tạo Link 2", str(e)),
                    status_code=500,
                )

            cur.execute(
                """
                UPDATE link_sessions
                SET sig_1_used = TRUE, step = 2, sig_2 = %s, t2 = %s
                WHERE session_id = %s
                """,
                (sig_2, now, session_id),
            )

    return RedirectResponse(url=short_url, status_code=302)


@app.get("/verify", response_class=HTMLResponse)
async def verify_callback(request: Request, sig: str = ""):
    ensure_tables()
    session_id = verify_cookie(request.cookies.get(COOKIE_NAME))
    if not session_id or not sig:
        return HTMLResponse(
            render_error_page(APP_NAME, "Phiên không hợp lệ", "Không tìm thấy phiên làm việc. Vui lòng mở lại từ app."),
            status_code=403,
        )

    now = int(time.time())
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM link_sessions WHERE session_id = %s", (session_id,))
            sess = cur.fetchone()

            if not sess or sess["completed"] or sess["step"] != 2:
                return HTMLResponse(
                    render_error_page(APP_NAME, "Phiên đã hết hạn", "Link này đã dùng hoặc không hợp lệ."),
                    status_code=403,
                )

            if sess["sig_2_used"] or not hmac.compare_digest(sess["sig_2"] or "", sig):
                cur.execute("UPDATE link_sessions SET completed = TRUE WHERE session_id = %s", (session_id,))
                return HTMLResponse(
                    render_error_page(APP_NAME, "Sai chữ ký Link 2", "Phát hiện sai chữ ký xác nhận. Vui lòng làm lại từ đầu."),
                    status_code=403,
                )

            elapsed = now - (sess["t2"] or now)
            if elapsed < MIN_WAIT_SECONDS:
                cur.execute("UPDATE link_sessions SET completed = TRUE WHERE session_id = %s", (session_id,))
                return HTMLResponse(
                    render_error_page(
                        APP_NAME,
                        "Phát hiện Tool Bypass!",
                        f"Bạn vượt Link 2 quá nhanh ({elapsed}s < {MIN_WAIT_SECONDS}s). Vui lòng vượt bằng tay từ đầu.",
                        f"/get-credit?uid={urllib.parse.quote(sess['uid'])}",
                    ),
                    status_code=403,
                )

            # Đánh dấu đã qua bước 2 hợp lệ -> bước 3 chờ xác nhận Turnstile
            cur.execute(
                "UPDATE link_sessions SET sig_2_used = TRUE, step = 3 WHERE session_id = %s",
                (session_id,),
            )

    return render_verify_page(APP_NAME, TURNSTILE_SITE_KEY)


@app.post("/api/claim-code")
async def claim_code(request: Request):
    ensure_tables()
    session_id = verify_cookie(request.cookies.get(COOKIE_NAME))
    if not session_id:
        return JSONResponse({"ok": False, "message": "Phiên làm việc hết hạn."}, status_code=403)

    body = await request.json()
    cf_token = (body.get("cf_turnstile_response") or "").strip()
    ip = get_client_ip(request)

    # Kiểm tra Cloudflare Turnstile nếu đã cấu hình key
    if TURNSTILE_SECRET_KEY:
        if not cf_token:
            return JSONResponse({"ok": False, "message": "Vui lòng hoàn thành xác nhận không phải robot."}, status_code=400)
        async with httpx.AsyncClient(timeout=10.0) as client:
            cf_res = await client.post(
                "https://challenges.cloudflare.com/turnstile/v0/siteverify",
                data={"secret": TURNSTILE_SECRET_KEY, "response": cf_token, "remoteip": ip},
            )
            cf_data = cf_res.json()
            if not cf_data.get("success"):
                return JSONResponse({"ok": False, "message": "Xác thực Turnstile thất bại, hãy thử lại."}, status_code=403)

    now = int(time.time())
    day_ago = now - 86400

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM link_sessions WHERE session_id = %s FOR UPDATE", (session_id,))
            sess = cur.fetchone()
            if not sess or sess["completed"] or sess["step"] != 3 or not sess["sig_1_used"] or not sess["sig_2_used"]:
                return JSONResponse({"ok": False, "message": "Chưa hoàn thành đủ 2 bước vượt link."}, status_code=403)

            cur.execute(
                "SELECT COUNT(*) AS cnt FROM redeem_codes WHERE ip = %s AND created_at >= %s",
                (ip, day_ago),
            )
            if cur.fetchone()["cnt"] >= MAX_CODES_PER_IP_DAY:
                return JSONResponse(
                    {"ok": False, "message": f"Mạng này đã đạt giới hạn {MAX_CODES_PER_IP_DAY} mã/ngày."},
                    status_code=429,
                )

            code = random_code(8)
            expires_at = now + CODE_EXPIRE_SECONDS
            cur.execute(
                "UPDATE link_sessions SET completed = TRUE WHERE session_id = %s",
                (session_id,),
            )
            cur.execute(
                """
                INSERT INTO redeem_codes (code, uid, ip, expires_at, used, created_at)
                VALUES (%s, %s, %s, %s, FALSE, %s)
                """,
                (code, sess["uid"], ip, expires_at, now),
            )

    return {
        "ok": True,
        "code": code,
        "deeplink": f"quizapp://redeem?code={code}",
        "expires_in": CODE_EXPIRE_SECONDS,
    }


# ================= API CHO APP ANDROID GỌI LÊN =================
@app.post("/api/init")
async def api_init(request: Request):
    ensure_tables()
    body = await request.json()
    uid = clean_uid(body.get("uid", ""))
    if not uid:
        return JSONResponse({"ok": False, "message": "Thiếu uid"}, status_code=400)

    now = int(time.time())
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (uid, credits, created_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (uid) DO NOTHING
                """,
                (uid, INITIAL_CREDITS, now),
            )
            cur.execute("SELECT credits FROM users WHERE uid = %s", (uid,))
            row = cur.fetchone()

    return {"ok": True, "credits": row["credits"]}


@app.post("/api/redeem")
async def api_redeem(request: Request):
    ensure_tables()
    body = await request.json()
    uid = clean_uid(body.get("uid", ""))
    code = (body.get("code") or "").strip().upper()

    if not uid or not code:
        return JSONResponse({"ok": False, "message": "Vui lòng nhập đầy đủ mã Code."}, status_code=400)

    now = int(time.time())
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (uid, credits, created_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (uid) DO NOTHING
                """,
                (uid, INITIAL_CREDITS, now),
            )
            cur.execute("SELECT * FROM redeem_codes WHERE code = %s FOR UPDATE", (code,))
            item = cur.fetchone()

            if not item:
                return JSONResponse({"ok": False, "message": "Mã Code không tồn tại."}, status_code=404)
            if item["used"]:
                return JSONResponse({"ok": False, "message": "Mã Code này đã được sử dụng."}, status_code=400)
            if now > item["expires_at"]:
                return JSONResponse({"ok": False, "message": "Mã Code đã hết hạn 5 phút."}, status_code=400)
            if item["uid"] != uid:
                return JSONResponse(
                    {"ok": False, "message": "Mã này thuộc về thiết bị khác, không thể dùng chung."},
                    status_code=403,
                )

            cur.execute("UPDATE redeem_codes SET used = TRUE WHERE code = %s", (code,))
            cur.execute(
                "UPDATE users SET credits = credits + %s WHERE uid = %s RETURNING credits",
                (REWARD_CREDITS, uid),
            )
            new_credits = cur.fetchone()["credits"]

    return {
        "ok": True,
        "credits": new_credits,
        "message": f"Nhận thành công +{REWARD_CREDITS} Credit!",
    }


@app.post("/api/solve")
async def api_solve(uid: str = Form(...), image: UploadFile = File(...)):
    ensure_tables()
    uid = clean_uid(uid)
    if not uid:
        return JSONResponse({"ok": False, "message": "Thiếu uid thiết bị."}, status_code=400)

    raw_bytes = await image.read()
    valid, jpeg_bytes, err_msg = validate_and_compress_image(raw_bytes)
    if not valid:
        return JSONResponse({"ok": False, "message": err_msg}, status_code=400)

    now = int(time.time())
    # Trừ tạm trước khi gọi AI để chặn spam gửi đồng thời nhiều request lúc còn 2 credit
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (uid, credits, created_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (uid) DO NOTHING
                """,
                (uid, INITIAL_CREDITS, now),
            )
            cur.execute(
                """
                UPDATE users
                SET credits = credits - %s
                WHERE uid = %s AND credits >= %s
                RETURNING credits
                """,
                (SOLVE_COST, uid, SOLVE_COST),
            )
            row = cur.fetchone()
            if not row:
                return JSONResponse(
                    {"ok": False, "message": f"Không đủ Credit (cần {SOLVE_COST} Credit/lần)."},
                    status_code=402,
                )
            remaining_credits = row["credits"]

    # Gọi AI; nếu lỗi thì hoàn lại Credit ngay lập tức
    try:
        answer = await call_ai_with_rotation(jpeg_bytes)
    except Exception as e:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET credits = credits + %s WHERE uid = %s",
                    (SOLVE_COST, uid),
                )
        return JSONResponse({"ok": False, "message": str(e)}, status_code=503)

    return {"ok": True, "answer": answer, "credits": remaining_credits}