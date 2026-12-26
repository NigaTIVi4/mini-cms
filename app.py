from flask import Flask, render_template, request, redirect, url_for, session, flash
import sqlite3, os, uuid
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

app = Flask(__name__)
app.secret_key = "super-secret-key-12345"

DB = "cms.db"
UPLOAD_FOLDER = os.path.join("static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "webp"}
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            is_admin INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS blocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            image TEXT,
            position INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            text TEXT NOT NULL
        );
        """)
        cols = [r[1] for r in conn.execute("PRAGMA table_info(blocks)").fetchall()]
        if "image" not in cols:
            conn.execute("ALTER TABLE blocks ADD COLUMN image TEXT")
        cur = conn.execute("SELECT id FROM users WHERE username='admin'")
        if not cur.fetchone():
            conn.execute(
                "INSERT INTO users(username, password, is_admin) VALUES (?, ?, 1)",
                ("admin", generate_password_hash("admin123"))
            )

init_db()

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            flash("Нужна авторизация администратора")
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return wrapper

def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXT

def save_image(file):
    if not file or file.filename == "":
        return None
    if not allowed_file(file.filename):
        flash("Неподдерживаемый формат картинки")
        return None
    ext = file.filename.rsplit(".", 1)[1].lower()
    name = f"{uuid.uuid4().hex}.{ext}"
    file.save(os.path.join(UPLOAD_FOLDER, name))
    return name

def delete_image(name):
    if name:
        path = os.path.join(UPLOAD_FOLDER, name)
        if os.path.exists(path):
            os.remove(path)

@app.route("/")
def index():
    with db() as conn:
        blocks = conn.execute("SELECT * FROM blocks ORDER BY position, id").fetchall()
    return render_template("index.html", blocks=blocks)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        if not username or not password:
            flash("Заполни все поля")
            return redirect(url_for("register"))
        try:
            with db() as conn:
                conn.execute(
                    "INSERT INTO users(username, password) VALUES (?, ?)",
                    (username, generate_password_hash(password))
                )
            flash("Зарегистрирован! Войди.")
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Такой пользователь уже есть")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip()
        password = request.form["password"]
        with db() as conn:
            user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user and check_password_hash(user["password"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = bool(user["is_admin"])
            return redirect(url_for("admin") if user["is_admin"] else url_for("index"))
        flash("Неверный логин или пароль")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form["name"].strip()
        email = request.form["email"].strip()
        text = request.form["text"].strip()
        if name and email and text:
            with db() as conn:
                conn.execute(
                    "INSERT INTO messages(name, email, text) VALUES (?, ?, ?)",
                    (name, email, text)
                )
            flash("Сообщение отправлено")
            return redirect(url_for("contact"))
        flash("Заполни все поля")
    return render_template("contact.html")

@app.route("/admin", methods=["GET", "POST"])
@admin_required
def admin():
    with db() as conn:
        if request.method == "POST":
            title = request.form["title"].strip()
            content = request.form["content"].strip()
            pos = int(request.form.get("position") or 0)
            image = save_image(request.files.get("image"))
            if title and content:
                conn.execute(
                    "INSERT INTO blocks(title, content, image, position) VALUES (?, ?, ?, ?)",
                    (title, content, image, pos)
                )
        blocks = conn.execute("SELECT * FROM blocks ORDER BY position, id").fetchall()
        messages = conn.execute("SELECT * FROM messages ORDER BY id DESC").fetchall()
    return render_template("admin.html", blocks=blocks, messages=messages)

@app.route("/admin/edit/<int:block_id>", methods=["GET", "POST"])
@admin_required
def edit_block(block_id):
    with db() as conn:
        block = conn.execute("SELECT * FROM blocks WHERE id=?", (block_id,)).fetchone()
        if not block:
            flash("Блок не найден")
            return redirect(url_for("admin"))
        if request.method == "POST":
            title = request.form["title"].strip()
            content = request.form["content"].strip()
            pos = int(request.form.get("position") or 0)
            new_image = block["image"]
            file = request.files.get("image")
            if file and file.filename:
                delete_image(block["image"])
                new_image = save_image(file)
            if request.form.get("remove_image"):
                delete_image(block["image"])
                new_image = None
            if title and content:
                conn.execute(
                    "UPDATE blocks SET title=?, content=?, image=?, position=? WHERE id=?",
                    (title, content, new_image, pos, block_id)
                )
                flash("Блок обновлён")
                return redirect(url_for("admin"))
        return render_template("edit_block.html", block=block)

@app.route("/admin/delete/<int:block_id>", methods=["POST"])
@admin_required
def delete_block(block_id):
    with db() as conn:
        block = conn.execute("SELECT image FROM blocks WHERE id=?", (block_id,)).fetchone()
        if block:
            delete_image(block["image"])
            conn.execute("DELETE FROM blocks WHERE id=?", (block_id,))
    return redirect(url_for("admin"))

@app.route("/admin/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        action = request.form.get("action")
        uid = request.form.get("user_id")
        with db() as conn:
            user = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not user:
                flash("Пользователь не найден")
                return redirect(url_for("users"))
            if action == "toggle_admin":
                if user["username"] == "admin":
                    flash("Нельзя снять права у главного админа")
                else:
                    conn.execute("UPDATE users SET is_admin=? WHERE id=?",
                                 (0 if user["is_admin"] else 1, uid))
                    flash("Роль обновлена")
            elif action == "delete":
                if user["username"] == "admin":
                    flash("Главного админа удалять нельзя")
                else:
                    conn.execute("DELETE FROM users WHERE id=?", (uid,))
                    flash("Пользователь удалён")
            elif action == "reset_password":
                new_pass = request.form.get("new_password", "").strip()
                if new_pass:
                    conn.execute("UPDATE users SET password=? WHERE id=?",
                                 (generate_password_hash(new_pass), uid))
                    flash("Пароль сменён")
                else:
                    flash("Введи новый пароль")
    with db() as conn:
        all_users = conn.execute("SELECT id, username, is_admin FROM users ORDER BY id").fetchall()
    return render_template("users.html", users=all_users)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)