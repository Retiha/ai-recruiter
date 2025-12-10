# ----------------- IMPORTS -----------------
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import os
import datetime
import openai
import re

# ----------------- FLASK SETUP -----------------
app = Flask(__name__)
app.secret_key = "YOUR_SECRET_KEY"

UPLOAD_FOLDER = "uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

# ----------------- TEMP DATA (IN-MEMORY DB) -----------------
users = {}  # username → {password, role}
jobs = []   # list of job dicts
applications = []  # list of all applications

# ----------------- OPENAI SETUP -----------------
openai.api_key = "YOUR_OPENAI_API_KEY"

# ----------------- HELPERS -----------------
def read_resume_text(filepath):
    ext = filepath.split('.')[-1].lower()
    text = ""
    if ext == "pdf":
        import pdfplumber
        with pdfplumber.open(filepath) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text + "\n"
    elif ext == "docx":
        from docx import Document
        doc = Document(filepath)
        for para in doc.paragraphs:
            text += para.text + "\n"
    else:
        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
            text = f.read()
    return text


def highlight_keywords(text, keywords):
    for kw in keywords.split(','):
        kw_clean = kw.strip()
        if kw_clean:
            text = re.sub(f"(?i)\\b{re.escape(kw_clean)}\\b", f"<mark>{kw_clean}</mark>", text)
    return text


def ai_screen_resume(resume_text, job_description, mandatory_keywords):
    """
    Simple local screening:
    - If resume contains all mandatory keywords → Suitable
    - If some keywords → Maybe Suitable
    - If none → Not Suitable
    """
    keywords = [kw.strip().lower() for kw in mandatory_keywords.split(",") if kw.strip()]
    resume_lower = resume_text.lower()

    match_count = sum(1 for kw in keywords if kw in resume_lower)

    if match_count == len(keywords) and len(keywords) > 0:
        suitability = "Suitable"
    elif match_count > 0:
        suitability = "Maybe Suitable"
    else:
        suitability = "Not Suitable"

    # Highlight keywords in resume text
    highlighted_resume = resume_text
    for kw in keywords:
        highlighted_resume = re.sub(f"(?i){re.escape(kw)}", f"<mark>{kw}</mark>", highlighted_resume)

    comment = f"Keywords matched: {match_count}/{len(keywords)}\n\n{highlighted_resume}"

    return suitability, comment

# ----------------- ROUTES -----------------

@app.route('/')
def home():
    return render_template('home.html')


# ----------------- SIGNUP -----------------
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form['username']
        password = generate_password_hash(request.form['password'])
        role = request.form['role']

        if username in users:
            flash("User already exists!", "danger")
            return redirect(url_for('signup'))

        users[username] = {"password": password, "role": role}
        flash("Account created! Please log in.", "success")
        return redirect(url_for('login'))

    return render_template('signup.html')


# ----------------- LOGIN -----------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        if username in users and check_password_hash(users[username]['password'], password):
            session['user'] = username
            session['role'] = users[username]['role']

            if session['role'] == 'candidate':
                return redirect(url_for('candidate_dashboard'))
            else:
                return redirect(url_for('recruiter_dashboard'))

        flash("Invalid username or password", "danger")

    return render_template('login.html')


# ----------------- LOGOUT -----------------
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('home'))


# ----------------- CANDIDATE DASHBOARD -----------------
@app.route('/candidate/dashboard', methods=['GET', 'POST'])
def candidate_dashboard():
    if 'user' not in session or session.get('role') != 'candidate':
        return redirect(url_for('login'))

    if request.method == 'POST':
        job_id = int(request.form.get('job_id'))
        resume = request.files.get('resume')

        if not resume:
            flash("Please upload your resume.", "warning")
            return redirect(url_for('candidate_dashboard'))

        filename = secure_filename(resume.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        resume.save(filepath)

        job = next((job for job in jobs if job['id'] == job_id), None)

        if not job:
            flash("Job not found.", "danger")
            return redirect(url_for('candidate_dashboard'))

        resume_text = read_resume_text(filepath)
        suitability, comment = ai_screen_resume(resume_text, job['description'], job['keywords'])

        applications.append({
            "job_id": job_id,
            "candidate": session['user'],
            "resume_file": filename,
            "suitability": suitability,
            "comment": comment,
            "status": "Applied"
        })

        flash(f"Applied to {job['title']} ({suitability})", "success")

    candidate_apps = [a for a in applications if a['candidate'] == session['user']]
    return render_template("candidate_dashboard.html", jobs=jobs, candidate_apps=candidate_apps)


# ----------------- RECRUITER DASHBOARD (FINAL FIXED) -----------------
@app.route('/recruiter/dashboard', methods=['GET', 'POST'])
def recruiter_dashboard():
    if 'user' not in session or session.get('role') != 'recruiter':
        return redirect(url_for('login'))

    filter_suitability = request.args.get('filter', "All")

    if request.method == 'POST':

        # ---- POST A NEW JOB ----
        if "post_job" in request.form:
            title = request.form.get('title')
            desc = request.form.get('description')
            keywords = request.form.get('keywords')

            if not title or not desc or not keywords:
                flash("Please fill all fields.", "warning")
            else:
                jobs.append({
                    "id": len(jobs) + 1,
                    "title": title,
                    "description": desc,
                    "keywords": keywords,
                    "posted_by": session['user'],
                    "date": datetime.date.today().strftime("%Y-%m-%d")
                })
                flash(f"Job '{title}' posted successfully!", "success")

        # ---- UPDATE APPLICANT STATUS ----
        if "update_status" in request.form:
            idx = int(request.form.get("app_index"))
            new_status = request.form.get("status")

            if 0 <= idx < len(applications):
                applications[idx]['status'] = new_status
                flash("Applicant status updated.", "success")

    # ---- FILTER APPLICATIONS ----
    filtered = applications
    if filter_suitability != "All":
        filtered = [a for a in applications if a['suitability'] == filter_suitability]

    return render_template(
        "recruiter_dashboard.html",
        jobs=jobs,
        applications=filtered,
        filter_suitability=filter_suitability
    )


# ----------------- RUN SERVER -----------------
if __name__ == '__main__':
    app.run(debug=True)
