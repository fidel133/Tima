import os, io, csv, sqlite3, urllib.parse
from datetime import date, datetime, timedelta
from flask import Flask, render_template_string, request, redirect, session, Response
try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
except ImportError:
    psycopg2 = None

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "multi-tenant-bill-99")
app.permanent_session_lifetime = timedelta(days=30)

@app.before_request
def keep_logged_in():
    session.permanent = True

DB = "bills.db"
DATABASE_URL = os.environ.get("DATABASE_URL")

class PgCursorWrapper:
    def __init__(self, cur):
        self.cur = cur
    def execute(self, sql, params=()):
        sql = sql.replace("?", "%s").replace("WHERE user=", 'WHERE "user"=').replace("users (user,", 'users ("user",')
        self.cur.execute(sql, params)
        return self
    def fetchone(self):
        return self.cur.fetchone()
    def fetchall(self):
        return self.cur.fetchall()

class PgConnWrapper:
    def __init__(self, conn):
        self.conn = conn
    def execute(self, sql, params=()):
        cur = PgCursorWrapper(self.conn.cursor(cursor_factory=RealDictCursor))
        return cur.execute(sql, params)
    def commit(self):
        self.conn.commit()
    def close(self):
        self.conn.close()

def get_db():
    if DATABASE_URL and psycopg2:
        db_url = DATABASE_URL
        if "://" in db_url and "@" in db_url:
            scheme, rest = db_url.split("://", 1)
            creds, host = rest.rsplit("@", 1)
            if ":" in creds:
                u, p = creds.split(":", 1)
                db_url = f"{scheme}://{u}:{urllib.parse.quote(p, safe='')}@{host}"
        c = PgConnWrapper(psycopg2.connect(db_url))
        c.execute('CREATE TABLE IF NOT EXISTS users (id SERIAL PRIMARY KEY, "user" TEXT UNIQUE, pwd TEXT, biz TEXT, pay TEXT, owner_email TEXT DEFAULT \'\', ref_text TEXT DEFAULT \'Account / Ref No.\', f1_text TEXT DEFAULT \'Main Fee\', f2_text TEXT DEFAULT \'Extra\', grace INT DEFAULT 3)')
        c.execute("CREATE TABLE IF NOT EXISTS bills (id SERIAL PRIMARY KEY, uid INT, ref TEXT, name TEXT, phone TEXT, email TEXT DEFAULT '', f1 INT, f2 INT, amt_paid INT DEFAULT 0, due TEXT, paid INT DEFAULT 0, paid_date TEXT DEFAULT '', mpesa_code TEXT DEFAULT '')")
    else:
        c = sqlite3.connect(DB)
        c.row_factory = sqlite3.Row
        c.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT UNIQUE, pwd TEXT, biz TEXT, pay TEXT, owner_email TEXT DEFAULT '', ref_text TEXT DEFAULT 'Account / Ref No.', f1_text DEFAULT 'Main Fee', f2_text DEFAULT 'Extra', grace INT DEFAULT 3)")
        c.execute("CREATE TABLE IF NOT EXISTS bills (id INTEGER PRIMARY KEY AUTOINCREMENT, uid INT, ref TEXT, name TEXT, phone TEXT, email TEXT DEFAULT '', f1 INT, f2 INT, amt_paid INT DEFAULT 0, due TEXT, paid INT DEFAULT 0, paid_date TEXT DEFAULT '', mpesa_code TEXT DEFAULT '')")
    return c

def clean_phone(p):
    p = "".join(c for c in p if c.isdigit())
    return "254" + p[1:] if p.startswith("0") else p

def next_mo(s):
    d = datetime.strptime(s, "%Y-%m-%d").date()
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    for day in (d.day, 30, 29, 28):
        try: return date(y, m, day).strftime("%Y-%m-%d")
        except ValueError: pass

AUTH_HTML = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Payment Tracker</title>
<style>*{box-sizing:border-box;font-family:sans-serif}body{background:#f1f5f9;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:16px}.box{background:#fff;padding:22px;border-radius:14px;width:100%;max-width:380px}h2{margin:0 0 4px;text-align:center}.sub{margin:0 0 14px;font-size:12px;color:#64748b;text-align:center}input,select{width:100%;padding:10px;border:1px solid #cbd5e1;border-radius:8px;font-size:14px;margin-bottom:9px;background:#fff}label{font-size:11px;font-weight:700;color:#475569;display:block;margin-bottom:2px}button{width:100%;padding:11px;border:none;border-radius:8px;background:#0f172a;color:#fff;font-weight:700;font-size:14px}.tabs{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:14px;background:#e2e8f0;padding:4px;border-radius:9px}.tab{text-align:center;padding:8px;font-size:13px;font-weight:700;border-radius:7px;cursor:pointer}.active{background:#fff;color:#0f172a}.err{background:#fee2e2;color:#991b1b;padding:8px;border-radius:7px;font-size:12px;margin-bottom:10px;text-align:center}</style></head>
<body><div class="box"><h2>Payment &amp; Bill Tracker</h2><p class="sub">M-Pesa Logging, Auto-Overdue &amp; Receipts</p>
{% if err %}<div class="err">{{ err }}</div>{% endif %}
<div class="tabs"><div id="t1" class="tab active" onclick="show('in')">Sign In</div><div id="t2" class="tab" onclick="show('up')">Create Account</div></div>
<form id="fin" method="POST" action="/login"><input name="user" placeholder="Username" required><input name="pwd" type="password" placeholder="Password" required><button>Sign In</button></form>
<form id="fup" method="POST" action="/signup" style="display:none">
<label>Business Type</label><select name="niche"><option value="rent">Landlord (Rent + Water)</option><option value="school">School (Tuition + Transport)</option><option value="shop">Shop (Goods Credit + Delivery)</option><option value="clinic">Clinic / Gym (Service + Plan)</option></select>
<label>Business / Property Name</label><input name="biz" placeholder="e.g. Emolga" required>
<label>Where Payments Are Sent</label><input name="pay" placeholder="e.g. Paybill 60400800" required>
<label>Grace Period (Days)</label><input name="grace" type="number" value="3" required>
<label>Username &amp; Password</label><input name="user" placeholder="Choose Username" required><input name="pwd" type="password" placeholder="Choose Password" required>
<button>Create Account</button></form>
<script>function show(m){fin.style.display=m=='in'?'block':'none';fup.style.display=m=='up'?'block':'none';t1.className='tab'+(m=='in'?' active':'');t2.className='tab'+(m=='up'?' active':'');}</script>
</div></body></html>"""

HTML = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{ s.biz }}</title>
<style>*{box-sizing:border-box;font-family:sans-serif}body{background:#f1f5f9;color:#0f172a;margin:0 auto;padding:14px;max-width:520px}.top{display:flex;justify-content:space-between;align-items:center;gap:6px}h1{font-size:19px;margin:0}.pill{font-size:11px;color:#334155;text-decoration:none;background:#e2e8f0;padding:5px 8px;border-radius:6px;font-weight:700}.csv{background:#dbeafe;color:#1e40af}.sub{font-size:12px;color:#64748b;margin:2px 0 12px}.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:12px}.stat{background:#fff;padding:10px;border-radius:10px;border:1px solid #e2e8f0}.lbl{font-size:10px;font-weight:700;color:#94a3b8;text-transform:uppercase}.val{font-size:13px;font-weight:800;margin-top:2px}.red{color:#dc2626}.amber{color:#d97706}.green{color:#059669}.card{background:#fff;padding:12px;border-radius:12px;border:1px solid #e2e8f0;margin-bottom:12px}.g2{display:grid;grid-template-columns:1fr 1fr;gap:8px}.full{grid-column:span 2}input{width:100%;padding:9px;border:1px solid #cbd5e1;border-radius:8px;font-size:14px;background:#fff}label{font-size:11px;font-weight:600;color:#475569;display:block;margin-bottom:2px}.btn{width:100%;padding:10px;border:none;border-radius:8px;font-weight:700;font-size:14px;background:#0f172a;color:#fff}.btn2{background:#e2e8f0;color:#0f172a;font-size:12px}.btnw{background:#fef3c7;color:#92400e;font-size:12px;margin-top:8px}.filters{display:grid;grid-template-columns:repeat(4,1fr);gap:5px;margin-bottom:10px}.ftab{background:#fff;border:1px solid #cbd5e1;padding:7px;border-radius:8px;font-size:11px;font-weight:700;text-align:center;cursor:pointer}.ftab.on{background:#0f172a;color:#fff;border-color:#0f172a}.bill{background:#fff;padding:12px;border-radius:12px;margin-bottom:10px;border-left:5px solid #3b82f6}.btop{display:flex;justify-content:space-between;gap:8px}.overdue{border-left-color:#dc2626}.grace{border-left-color:#f59e0b}.paid{border-left-color:#10b981;opacity:.9}.tag{background:#0f172a;color:#fff;font-size:11px;font-weight:700;padding:2px 6px;border-radius:4px}.badge{display:inline-block;font-size:10px;font-weight:800;padding:3px 8px;border-radius:99px;margin-top:5px}.b-red{background:#fee2e2;color:#991b1b}.b-amber{background:#fef3c7;color:#92400e}.b-blue{background:#dbeafe;color:#1e40af}.b-green{background:#d1fae5;color:#065f46}.act{display:flex;flex-direction:column;gap:5px;min-width:105px}.wa{background:#16a34a;color:#fff;text-decoration:none;text-align:center;padding:7px;border-radius:6px;font-size:11px;font-weight:700}.rcpt{background:#0284c7;color:#fff;text-decoration:none;text-align:center;padding:7px;border-radius:6px;font-size:11px;font-weight:700}.pform{display:flex;flex-direction:column;gap:3px}.pform input{padding:4px 6px;font-size:11px}.pform button{padding:5px;font-size:10px;border:none;border-radius:5px;background:#334155;color:#fff;font-weight:700}.links{display:flex;justify-content:space-around;font-size:11px;margin-top:2px}.links a{text-decoration:none;font-weight:600}</style></head>
<body><div class="top"><h1>{{ s.biz }}</h1><div><a href="/export" class="pill csv">All Report</a> <a href="/logout" class="pill">Logout</a></div></div>
<div class="sub">{{ s.pay }} &bull; Overdue after {{ s.grace }}d</div>
<details class="card"><summary style="font-size:12px;font-weight:700">Business Settings, Password &amp; Monthly Reset</summary>
<form method="POST" action="/settings" class="g2" style="margin-top:10px"><div class="full"><label>Business Name</label><input name="biz" value="{{ s.biz }}" required></div><div class="full"><label>Where Payment Is Made</label><input name="pay" value="{{ s.pay }}" required></div><div><label>ID Label</label><input name="ref" value="{{ s.ref }}" required></div><div><label>Grace Days</label><input name="grace" type="number" value="{{ s.grace }}" required></div><div><label>Charge 1</label><input name="f1" value="{{ s.f1 }}" required></div><div><label>Charge 2</label><input name="f2" value="{{ s.f2 }}" required></div><div class="full"><label>New Password (Leave blank to keep)</label><input name="pwd" type="password" placeholder="••••••"></div><button class="btn btn2 full">Save Changes</button></form>
<form method="POST" action="/rollover" onsubmit="return confirm('Advance due dates by 1 month and reset payments?')"><button class="btn btnw">Start New Month (Reset All)</button></form></details>
<div class="stats"><div class="stat"><div class="lbl">Unpaid Bal</div><div class="val red">KES {{ "{:,}".format(unpaid) }}</div></div><div class="stat"><div class="lbl">Overdue</div><div class="val amber">{{ od }} Clients</div></div><div class="stat"><div class="lbl">Collected</div><div class="val green">KES {{ "{:,}".format(paid) }}</div></div></div>
<form method="POST" action="/add" class="card g2"><input name="ref" placeholder="{{ s.ref }}" required><input name="name" placeholder="Client / Tenant Name" required><input name="phone" placeholder="WhatsApp (07... or 254...)" required><input name="due" type="date" required><input name="f1" type="number" placeholder="{{ s.f1 }} (KES)" required><input name="f2" type="number" placeholder="{{ s.f2 }} (KES)" value="0" required><button class="btn full">+ Add Record</button></form>
<input id="q" onkeyup="filterBills()" placeholder="Search by name, {{ s.ref }} or M-Pesa code..." style="margin-bottom:8px">
<div class="filters"><div class="ftab on" onclick="setF('all',this)">All</div><div class="ftab" onclick="setF('overdue',this)">Overdue</div><div class="ftab" onclick="setF('unpaid',this)">Unpaid</div><div class="ftab" onclick="setF('paid',this)">Paid</div></div>
{% for i in items %}<div class="bill {{ i.cc }}" data-st="{{ i.ftype }}" data-txt="{{ (i.b.name ~ ' ' ~ i.b.ref ~ ' ' ~ i.b.mpesa_code)|lower }}"><div class="btop"><div><div><span class="tag">{{ i.b.ref }}</span> <b>{{ i.b.name }}</b></div><div style="font-size:12px;color:#475569;margin-top:3px">{{ s.f1 }}: <b>{{ "{:,}".format(i.b.f1) }}</b> + {{ s.f2 }}: <b>{{ "{:,}".format(i.b.f2) }}</b>{% if i.b.amt_paid > 0 %} &bull; Paid: <b style="color:#059669">{{ "{:,}".format(i.b.amt_paid) }}</b>{% endif %}</div><div style="font-size:13px;font-weight:800;margin-top:2px">Balance: KES {{ "{:,}".format(i.bal) }} <span style="font-weight:400;font-size:11px;color:#64748b">Due {{ i.b.due }}</span></div>{% if i.b.mpesa_code or i.b.paid_date %}<div style="font-size:11px;color:#059669;margin-top:2px">Ref: <b>{{ i.b.mpesa_code or 'Cash/Bank' }}</b> ({{ i.b.paid_date }})</div>{% endif %}<span class="badge {{ i.bc }}">{{ i.st }}</span></div><div class="act">{% if not i.b.paid %}<a href="{{ i.wa }}" target="_blank" class="wa">WhatsApp</a><form method="POST" action="/part/{{ i.b.id }}" class="pform"><input name="amt" type="number" placeholder="Amt (blank=full)"><input name="code" placeholder="M-Pesa Code"><button>Record Pay</button></form>{% else %}<a href="{{ i.rcpt }}" target="_blank" class="rcpt">WA Receipt</a>{% endif %}<div class="links"><a href="#" onclick="toggleEdit({{ i.b.id }});return false" style="color:#2563eb">Edit</a><a href="/export/{{ i.b.id }}" style="color:#059669">Statement</a><a href="/del/{{ i.b.id }}" style="color:#ef4444">Delete</a></div></div></div>
<form id="ed{{ i.b.id }}" method="POST" action="/edit/{{ i.b.id }}" class="g2" style="display:none;margin-top:10px;padding-top:10px;border-top:1px dashed #cbd5e1"><input name="ref" value="{{ i.b.ref }}" required><input name="name" value="{{ i.b.name }}" required><input name="phone" value="{{ i.b.phone }}" required><input name="due" type="date" value="{{ i.b.due }}" required><input name="f1" type="number" value="{{ i.b.f1 }}" required><input name="f2" type="number" value="{{ i.b.f2 }}" required><button class="btn btn2 full">Update Record</button></form></div>{% endfor %}
<script>let curF='all';function setF(f,el){curF=f;document.querySelectorAll('.ftab').forEach(t=>t.classList.remove('on'));el.classList.add('on');filterBills();}function filterBills(){const v=q.value.toLowerCase();document.querySelectorAll('.bill').forEach(b=>{const mTxt=b.dataset.txt.includes(v);const st=b.dataset.st;const mSt=curF=='all'||(curF=='unpaid'&&st!='paid')||st==curF;b.style.display=(mTxt&&mSt)?'block':'none';});}function toggleEdit(id){const el=document.getElementById('ed'+id);el.style.display=el.style.display=='none'?'grid':'none';}</script></body></html>"""

STMT_HTML = """<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>{{ title }}</title>
<style>*{box-sizing:border-box;font-family:sans-serif}body{background:#f1f5f9;padding:12px;margin:0;color:#0f172a}.btns{max-width:440px;margin:0 auto 10px;display:grid;grid-template-columns:1fr 1fr 1fr auto;gap:5px}.btn{padding:9px 6px;border:none;border-radius:8px;font-weight:700;font-size:11px;cursor:pointer;text-decoration:none;text-align:center;background:#0f172a;color:#fff}.btn2{background:#e2e8f0;color:#0f172a}.sheet{background:#fff;max-width:440px;margin:auto;padding:18px;border-radius:12px;box-shadow:0 4px 12px rgba(0,0,0,.06)}.hdr{border-bottom:2px solid #0f172a;padding-bottom:10px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:flex-start;gap:8px}h2{margin:0;font-size:18px}.meta{font-size:11px;color:#475569;margin-top:3px}.row{border:1px solid #e2e8f0;border-radius:9px;padding:10px;margin-bottom:8px;font-size:12px}.rtop{display:flex;justify-content:space-between;align-items:center;margin-bottom:4px}.rgrid{display:grid;grid-template-columns:1fr 1fr;gap:4px;color:#475569;font-size:11px;margin-top:5px;padding-top:5px;border-top:1px dashed #e2e8f0}.tot{margin-top:12px;padding-top:10px;border-top:2px solid #0f172a;display:flex;justify-content:space-between;font-size:12px}@page{size:{{ '115mm 145mm' if rows|length==1 else 'auto' }};margin:6mm}@media print{.btns{display:none}body{background:#fff;padding:0}.sheet{box-shadow:none;max-width:100%;border-radius:0}}</style></head>
<body><div class="btns"><button onclick="saveImg()" class="btn" style="background:#16a34a">Save Image</button><button onclick="window.print()" class="btn">Print / PDF</button><a href="{{ xls_url }}" class="btn btn2">Excel</a><a href="/" class="btn btn2">Back</a></div>
<div id="card" class="sheet"><div class="hdr"><div><h2>{{ s.biz }}</h2><div class="meta">{{ s.pay }}</div></div><div style="text-align:right"><b style="font-size:12px">{{ title }}</b><div class="meta">{{ today }}</div></div></div>
{% for r in rows %}<div class="row"><div class="rtop"><div><span style="background:#0f172a;color:#fff;padding:2px 6px;border-radius:4px;font-size:10px;font-weight:700">{{ r.ref }}</span> <b>{{ r.name }}</b></div><b style="color:{{ '#059669' if r.st=='PAID' else '#dc2626' }};font-size:11px">{{ r.st }}</b></div>
<div style="font-size:11px;color:#64748b">Phone: {{ r.phone }} &bull; Due: {{ r.due }}</div>
<div class="rgrid"><div>{{ s.f1 }}: <b>KES {{ "{:,}".format(r.f1) }}</b></div><div>{{ s.f2 }}: <b>KES {{ "{:,}".format(r.f2) }}</b></div><div>Paid: <b style="color:#059669">KES {{ "{:,}".format(r.amt_paid) }}</b></div><div>Balance: <b style="color:#dc2626">KES {{ "{:,}".format(r.bal) }}</b></div></div>
{% if r.mpesa_code or r.paid_date %}<div style="font-size:10px;color:#059669;margin-top:5px">Payment Ref: <b>{{ r.mpesa_code or 'Confirmed' }}</b> ({{ r.paid_date }})</div>{% endif %}</div>{% endfor %}
<div class="tot"><div>Collected: <b style="color:#059669">KES {{ "{:,}".format(t_paid) }}</b></div><div>Balance Due: <b style="color:#dc2626">KES {{ "{:,}".format(t_bal) }}</b></div></div></div>
<script>function saveImg(){const cv=document.createElement("canvas"),rows=document.querySelectorAll(".row");cv.width=720;cv.height=240+rows.length*165;const x=cv.getContext("2d");x.fillStyle="#fff";x.fillRect(0,0,cv.width,cv.height);x.fillStyle="#0f172a";x.font="bold 28px sans-serif";x.fillText({{ s.biz|tojson }},32,50);x.font="18px sans-serif";x.fillStyle="#475569";x.fillText({{ s.pay|tojson }},32,78);x.textAlign="right";x.fillStyle="#0f172a";x.font="bold 20px sans-serif";x.fillText({{ title|tojson }},688,50);x.font="17px sans-serif";x.fillStyle="#475569";x.fillText({{ today|string|tojson }},688,78);x.textAlign="left";x.fillRect(32,98,656,3);let y=135;rows.forEach(r=>{x.strokeStyle="#cbd5e1";x.lineWidth=2;x.strokeRect(32,y-24,656,145);const l=r.innerText.split("\n").filter(Boolean);x.fillStyle="#0f172a";x.font="bold 21px sans-serif";x.fillText(l.slice(0,2).join("  |  "),48,y+6);x.fillStyle="#334155";x.font="18px sans-serif";x.fillText(l.slice(2,5).join("   "),48,y+40);x.fillStyle="#059669";x.font="bold 18px sans-serif";x.fillText(l.slice(5).join("   "),48,y+74);y+=165;});x.fillStyle="#0f172a";x.fillRect(32,y-10,656,3);x.font="bold 21px sans-serif";x.fillStyle="#059669";x.fillText("Collected: KES {{ '{:,}'.format(t_paid) }}",32,y+32);x.textAlign="right";x.fillStyle="#dc2626";x.fillText("Balance Due: KES {{ '{:,}'.format(t_bal) }}",688,y+32);const a=document.createElement("a");a.download="receipt_{{ today }}.png";a.href=cv.toDataURL("image/png");a.click();}</script></body></html>"""

NICHES = {"rent": ("House / Unit", "Rent", "Water Bill"), "school": ("Adm / Class", "Tuition Fee", "Transport"), "shop": ("Receipt / Acc No.", "Goods Balance", "Delivery"), "clinic": ("Member ID", "Service Fee", "Extra")}

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        c = get_db(); u = c.execute("SELECT * FROM users WHERE user=? AND pwd=?", (request.form["user"].strip().lower(), request.form["pwd"])).fetchone(); c.close()
        if u: session["uid"] = u["id"]; return redirect("/")
        return render_template_string(AUTH_HTML, err="Wrong username or password")
    return render_template_string(AUTH_HTML, err="")

@app.route("/signup", methods=["POST"])
def signup():
    f = request.form; ref, f1, f2 = NICHES.get(f.get("niche"), ("Account / Ref No.", "Main Fee", "Extra"))
    c = get_db()
    try:
        cur = c.execute("INSERT INTO users (user,pwd,biz,pay,ref,f1,f2,grace) VALUES (?,?,?,?,?,?,?,?)", (f["user"].strip().lower(), f["pwd"], f["biz"].strip(), f["pay"].strip(), ref, f1, f2, int(f["grace"] or 3)))
        c.commit(); session["uid"] = cur.lastrowid; c.close(); return redirect("/")
    except Exception:
        c.close(); return render_template_string(AUTH_HTML, err="Username already taken")

@app.route("/logout")
def logout(): session.clear(); return redirect("/login")

@app.route("/")
def index():
    if not session.get("uid"): return redirect("/login")
    today = date.today(); c = get_db(); s = c.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    if not s: session.clear(); return redirect("/login")
    rows = c.execute("SELECT * FROM bills WHERE uid=? ORDER BY paid ASC, due ASC", (s["id"],)).fetchall(); c.close()
    items, unpaid, paid, od = [], 0, 0, 0
    for b in rows:
        tot = b["f1"] + b["f2"]; bal = max(tot - b["amt_paid"], 0); dl = (today - datetime.strptime(b["due"], "%Y-%m-%d").date()).days
        paid += b["amt_paid"]
        if b["paid"] or bal == 0: st, cc, bc, ftype = "PAID", "paid", "b-green", "paid"
        else:
            unpaid += bal
            if dl >= s["grace"]: od += 1; st, cc, bc, ftype = f"OVERDUE ({dl}D) - REMIND", "overdue", "b-red", "overdue"
            elif dl > 0: st, cc, bc, ftype = f"GRACE ({dl}D LATE)", "grace", "b-amber", "unpaid"
            else: st, cc, bc, ftype = f"DUE IN {abs(dl)} DAYS", "", "b-blue", "unpaid"
        ph = clean_phone(b["phone"]); sl = chr(47)
        msg = f"Hello {b['name']} ({s['ref']}: {b['ref']}), reminder from *{s['biz']}*:\n- {s['f1']}: KES {b['f1']:,}\n- {s['f2']}: KES {b['f2']:,}\n- Paid: KES {b['amt_paid']:,}\n*Balance Due: KES {bal:,}* (Due: {b['due']}).\nPay via: {s['pay']}. Thank you."
        rcpt_msg = f"*PAYMENT RECEIPT — {s['biz']}*\nClient: {b['name']} ({s['ref']}: {b['ref']})\nAmount Paid: *KES {tot:,}*\nRef/M-Pesa: *{b['mpesa_code'] or 'Confirmed'}*\nDate: {b['paid_date'] or today}\nBalance: *KES 0*\nThank you!"
        items.append({"b": b, "tot": tot, "bal": bal, "st": st, "cc": cc, "bc": bc, "ftype": ftype, "wa": f"https:{sl}{sl}wa.me{sl}{ph}?text={urllib.parse.quote(msg)}", "rcpt": f"https:{sl}{sl}wa.me{sl}{ph}?text={urllib.parse.quote(rcpt_msg)}"})
    return render_template_string(HTML, s=s, items=items, unpaid=unpaid, paid=paid, od=od)

@app.route("/export")
@app.route("/export/<int:bid>")
def export_view(bid=None):
    if not session.get("uid"): return redirect("/login")
    c = get_db(); s = c.execute("SELECT * FROM users WHERE id=?", (session["uid"],)).fetchone()
    q = "SELECT * FROM bills WHERE uid=? AND id=?" if bid else "SELECT * FROM bills WHERE uid=? ORDER BY paid ASC, due ASC"
    raw = c.execute(q, (session["uid"], bid) if bid else (session["uid"],)).fetchall(); c.close()
    rows, t_paid, t_bal = [], 0, 0
    for b in raw:
        d = dict(b); tot = d["f1"] + d["f2"]; d["bal"] = max(tot - d["amt_paid"], 0)
        d["st"] = "PAID" if d["paid"] else "UNPAID"; t_paid += d["amt_paid"]; t_bal += d["bal"]; rows.append(d)
    if request.args.get("fmt") == "xls":
        out = io.StringIO(); w = csv.writer(out, delimiter="\t")
        w.writerow([s["ref"], "Name", "Phone", s["f1"], s["f2"], "Paid", "Balance", "Due Date", "Status", "M-Pesa Code", "Paid Date"])
        for r in rows: w.writerow([r["ref"], r["name"], r["phone"], r["f1"], r["f2"], r["amt_paid"], r["bal"], r["due"], r["st"], r["mpesa_code"], r["paid_date"]])
        return Response(out.getvalue(), mimetype="application/vnd.ms-excel", headers={"Content-Disposition": f"attachment;filename=statement_{date.today()}.xls"})
    title = f"Statement: {rows[0]['name']}" if (bid and rows) else "All Accounts Statement"
    return render_template_string(STMT_HTML, s=s, rows=rows, title=title, today=date.today(), t_paid=t_paid, t_bal=t_bal, xls_url=f"/export/{bid}?fmt=xls" if bid else "/export?fmt=xls")

@app.route("/part/<int:bid>", methods=["POST"])
def part_pay(bid):
    if not session.get("uid"): return redirect("/login")
    c = get_db(); b = c.execute("SELECT * FROM bills WHERE id=? AND uid=?", (bid, session["uid"])).fetchone()
    if b:
        tot = b["f1"] + b["f2"]; rem = max(tot - b["amt_paid"], 0)
        amt = int(request.form["amt"]) if request.form.get("amt") else rem
        code = request.form.get("code", "").strip().upper() or b["mpesa_code"]
        new_paid = min(b["amt_paid"] + amt, tot)
        c.execute("UPDATE bills SET amt_paid=?, paid=?, paid_date=?, mpesa_code=? WHERE id=?", (new_paid, 1 if new_paid >= tot else 0, str(date.today()), code, bid)); c.commit()
    c.close(); return redirect("/")

@app.route("/edit/<int:bid>", methods=["POST"])
def edit(bid):
    if not session.get("uid"): return redirect("/login")
    c = get_db(); f = request.form
    c.execute("UPDATE bills SET ref=?,name=?,phone=?,due=?,f1=?,f2=? WHERE id=? AND uid=?", (f["ref"].strip().upper(), f["name"].strip(), f["phone"].strip(), f["due"], int(f["f1"]), int(f["f2"] or 0), bid, session["uid"])); c.commit(); c.close(); return redirect("/")

@app.route("/settings", methods=["POST"])
def settings():
    if not session.get("uid"): return redirect("/login")
    c = get_db(); f = request.form; cur_p = c.execute("SELECT pwd FROM users WHERE id=?", (session["uid"],)).fetchone()["pwd"]
    c.execute("UPDATE users SET biz=?,pay=?,ref=?,f1=?,f2=?,grace=?,pwd=? WHERE id=?", (f["biz"].strip(), f["pay"].strip(), f["ref"].strip(), f["f1"].strip(), f["f2"].strip(), int(f["grace"] or 3), f["pwd"].strip() or cur_p, session["uid"])); c.commit(); c.close(); return redirect("/")

@app.route("/rollover", methods=["POST"])
def rollover():
    if not session.get("uid"): return redirect("/login")
    c = get_db()
    for r in c.execute("SELECT id,due FROM bills WHERE uid=?", (session["uid"],)).fetchall(): c.execute("UPDATE bills SET due=?,amt_paid=0,paid=0,paid_date='',mpesa_code='' WHERE id=?", (next_mo(r["due"]), r["id"]))
    c.commit(); c.close(); return redirect("/")

@app.route("/add", methods=["POST"])
def add():
    if not session.get("uid"): return redirect("/login")
    c = get_db(); f = request.form
    c.execute("INSERT INTO bills (uid,ref,name,phone,f1,f2,due) VALUES (?,?,?,?,?,?,?)", (session["uid"], f["ref"].strip().upper(), f["name"].strip(), f["phone"].strip(), int(f["f1"]), int(f["f2"] or 0), f["due"])); c.commit(); c.close(); return redirect("/")

@app.route("/del/<int:bid>")
def delete(bid):
    if not session.get("uid"): return redirect("/login")
    c = get_db(); c.execute("DELETE FROM bills WHERE id=? AND uid=?", (bid, session["uid"])); c.commit(); c.close(); return redirect("/")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
