'''from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText
import google.generativeai as genai
import os
from dotenv import load_dotenv

# =========================
# Load environment variables
# =========================
load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "defaultsecret")

# =========================
# Custom Jinja2 Filter for Date Formatting
# =========================
@app.template_filter('strftime')
def _jinja2_filter_datetime(date, fmt=None):
    """Format a date/datetime object to a string."""
    if fmt:
        return date.strftime(fmt)
    else:
        return date.strftime('%Y-%m-%d')

# =========================
# MySQL Configuration
# =========================
db_config = {
    'host': 'localhost',
    'user': os.getenv('DB_USER', 'root'),
    'password': os.getenv('DB_PASSWORD', 'admin'),
    'database': os.getenv('DB_NAME', 'mealplanner')
}

# =========================
# Helper Functions
# =========================
def get_db_connection():
    """Establishes a connection to the MySQL database."""
    return mysql.connector.connect(**db_config)

def send_email(to_email, subject, body):
    """Sends an email using the configured SMTP server."""
    sender = os.getenv("EMAIL_USER")
    password = os.getenv("EMAIL_PASS")

    msg = MIMEText(body, "html")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email

    try:
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(msg)
        print("✅ Email sent successfully")
    except Exception as e:
        print("❌ Email sending failed:", e)

# =========================
# Gemini AI for Suggestions
# =========================
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-flash")

def generate_healthy_suggestion(meal_name):
    """Generates a short, healthy eating suggestion using Gemini API."""
    try:
        prompt = f"Give a short healthy eating suggestion related to {meal_name}. Limit to 2 lines."
        response = model.generate_content(prompt)
        return response.text.strip() if response else "Eat balanced and fresh foods."
    except Exception as e:
        print(f"❌ Error generating suggestion: {e}")
        return "Eat balanced and fresh foods."

# =========================
# Routes
# =========================

@app.route('/')
def home():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

# --- User Registration ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')

        if not (name and email and password):
            flash("All fields are required!", "warning")
            return redirect(url_for('register'))

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor()
            
            # Storing plain password in password_hash field as per original logic (NOT SECURE)
            cur.execute(
                "INSERT INTO user (username, email, password_hash) VALUES (%s, %s, %s)", 
                (name, email, password) 
            )
            con.commit()
            flash("Registration successful! Please login.", "success")
            return redirect(url_for('login'))
        except mysql.connector.IntegrityError:
            flash("Email or Username already exists!", "danger")
            return redirect(url_for('register'))
        except Exception as e:
            flash(f"An error occurred: {e}", "danger")
            return redirect(url_for('register'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('register.html')

# --- User Login ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor(dictionary=True)
            # ⚠️ WARNING: This query checks for plain-text password, which is highly INSECURE.
            cur.execute(
                "SELECT id, email FROM user WHERE email=%s AND password_hash=%s", 
                (email, password)
            )
            user = cur.fetchone()
            
            if user:
                session['user_id'] = user['id']
                session['user_email'] = user['email']
                # 🎉 Successful login, redirects to dashboard
                return redirect(url_for('dashboard')) 
            else:
                flash("Invalid email or password!", "danger")
                return redirect(url_for('login'))
        except Exception as e:
            flash(f"An error occurred: {e}", "danger")
            return redirect(url_for('login'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('login.html')

# --- Dashboard ---
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        
        schedule_data = {}
        today = datetime.now()
        
        # Fetch meal schedule for the next 7 days
        for i in range(7):
            date = today + timedelta(days=i)
            day_str = date.strftime('%Y-%m-%d')
            
            # Format the display date
            day_display = date.strftime('%A, %b %d')  # e.g., "Monday, Nov 06"
            
            schedule_data[day_str] = {
                'display_date': day_display,
                'meals': []
            }
            
            # Using the DATETIME column 'meal_time' for scheduling
            cur.execute("""
                SELECT s.meal_type, s.meal_time, r.title, r.id AS recipe_id
                FROM schedule s
                JOIN recipe r ON s.recipe_id = r.id
                WHERE s.user_id = %s AND DATE(s.meal_time) = %s
                ORDER BY s.meal_time
            """, (session['user_id'], day_str))
            
            day_meals = cur.fetchall()
            for meal in day_meals:
                meal['time_formatted'] = meal['meal_time'].strftime('%I:%M %p') if meal['meal_time'] else "N/A"
                meal['suggestion'] = generate_healthy_suggestion(meal['title'])
                schedule_data[day_str]['meals'].append(meal)
        
        return render_template('dashboard.html', schedule_data=schedule_data)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('login'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Add Recipe ---
@app.route('/add_recipe', methods=['GET', 'POST'])
def add_recipe():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        title = request.form.get('title')
        directions = request.form.get('directions')
        ingredients = request.form.getlist('ingredient')
        quantities = request.form.getlist('quantity')
        units = request.form.getlist('unit')

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor()
            
            cur.execute("INSERT INTO recipe (user_id, title, directions) VALUES (%s, %s, %s)",
                        (session['user_id'], title, directions))
            recipe_id = cur.lastrowid
    
            for i in range(len(ingredients)):
                if ingredients[i].strip():
                    cur.execute("INSERT INTO ingredient (recipe_id, name, quantity, unit) VALUES (%s, %s, %s, %s)",
                                (recipe_id, ingredients[i], quantities[i], units[i]))
    
            con.commit()
            flash("Recipe added successfully!", "success")
            return redirect(url_for('view_recipes'))
        except Exception as e:
            if con:
                con.rollback()
            flash(f"Error adding recipe: {e}", "danger")
            return redirect(url_for('add_recipe'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('add_recipe.html')

# --- View Recipes ---
@app.route('/view_recipes')
def view_recipes():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("SELECT id, title, directions FROM recipe WHERE user_id=%s", (session['user_id'],))
        recipes = cur.fetchall()
        
        # Fetch ingredients for each recipe
        for recipe in recipes:
            cur.execute("SELECT name, quantity, unit FROM ingredient WHERE recipe_id=%s", (recipe['id'],))
            recipe['ingredients'] = cur.fetchall()
        
        return render_template('view_recipes.html', recipes=recipes)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Schedule Meals ---
@app.route('/schedule_meal', methods=['GET', 'POST'])
def schedule_meal():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("SELECT id, title FROM recipe WHERE user_id=%s", (session['user_id'],))
        recipes = cur.fetchall()

        if request.method == 'POST':
            # Combined date and time into a single DATETIME object
            date = request.form.get('date')
            time = request.form.get('time')
            meal_time_str = f"{date} {time}:00"
            
            meal_type = request.form.get('meal_type')
            recipe_id = request.form.get('recipe_id')

            try:
                # Insert into schedule using the combined meal_time
                cur.execute(
                    "INSERT INTO schedule (user_id, day, meal_type, meal_time, recipe_id) VALUES (%s, %s, %s, %s, %s)",
                    (session['user_id'], datetime.strptime(date, '%Y-%m-%d').strftime('%A'), meal_type, meal_time_str, recipe_id)
                )
                con.commit()
                flash("Meal scheduled successfully!", "success")
                return redirect(url_for('dashboard'))
            except Exception as e:
                con.rollback()
                flash(f"Error scheduling meal: {e}", "danger")
                return redirect(url_for('schedule_meal'))
        
        # For GET request
        today_date = datetime.now().strftime('%Y-%m-%d')
        return render_template('schedule_meal.html', recipes=recipes, today_date=today_date)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Grocery List View (Automatic Aggregation) ---
@app.route('/grocery_list')
def grocery_list():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        # This query automatically aggregates all ingredients from all currently scheduled meals
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("""
            SELECT 
                i.name, 
                i.unit,
                SUM(CAST(i.quantity AS DECIMAL(10,2))) AS total_qty
            FROM ingredient i
            JOIN recipe r ON i.recipe_id = r.id
            JOIN schedule s ON s.recipe_id = r.id
            WHERE s.user_id = %s
            GROUP BY i.name, i.unit
            ORDER BY i.name
        """, (session['user_id'],))
        grocery = cur.fetchall()
        
        return render_template('grocery_list.html', grocery=grocery)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Daily Reminder Logic (Simplified/Placeholder) ---
@app.route('/send_daily_reminders_manual') 
def send_daily_reminders_manual():
    # Only run if user is logged in
    if 'user_id' not in session:
        flash("Please log in to check reminders.", "info")
        return redirect(url_for('login'))

    user_email = session.get('user_email')
    
    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        
        # Check for today's scheduled meals or reminders from the queue
        cur.execute("""
            SELECT s.meal_type, r.title, s.meal_time
            FROM schedule s
            JOIN recipe r ON s.recipe_id = r.id
            WHERE s.user_id = %s AND DATE(s.meal_time) = CURDATE()
            ORDER BY s.meal_time
        """, (session['user_id'],))
        meals = cur.fetchall()
        
        if meals and user_email:
            body = "<h3>Good Morning!</h3><p>Here's your meal plan for today:</p><ul>"
            for m in meals:
                suggestion = generate_healthy_suggestion(m['title'])
                time_str = m['meal_time'].strftime('%I:%M %p')
                body += f"<li><b>{m['meal_type'].capitalize()} at {time_str}:</b> {m['title']}<br><i>{suggestion}</i></li>"
            body += "</ul><p>Stay healthy and hydrated! 🌿</p>"
            
            send_email(user_email, "🍽 Your Meal Plan Reminder", body)
            flash("Manual reminder email sent (check console for success/fail).", "success")
        else:
            flash("No meals scheduled for today or email missing.", "info")
        
        return redirect(url_for('dashboard'))
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()


# --- Logout ---
@app.route('/logout')
def logout():
    session.clear()
    flash("Logged out successfully!", "info")
    return redirect(url_for('login'))

# =========================
# Run App
# =========================
if __name__ == '__main__':
    # Setting use_reloader=False stops the app from running the reminder logic twice on startup
    app.run(debug=True)'''



from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from datetime import datetime, timedelta
import smtplib
from email.mime.text import MIMEText
import google.generativeai as genai
import os
from dotenv import load_dotenv

# =========================
# Load environment variables
# =========================
load_dotenv()
app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "defaultsecret")

# =========================
# Custom Jinja2 Filter for Date Formatting
# =========================
@app.template_filter('strftime')
def _jinja2_filter_datetime(date, fmt=None):
    """Format a date/datetime object to a string."""
    if fmt:
        return date.strftime(fmt)
    else:
        return date.strftime('%Y-%m-%d')

# =========================
# MySQL Configuration
# =========================
db_config = {
    'host': 'localhost',
    'user': os.getenv('DB_USER', 'root'),
    'password': os.getenv('DB_PASSWORD', 'admin'),
    'database': os.getenv('DB_NAME', 'mealplanner')
}

# =========================
# Helper Functions
# =========================
def get_db_connection():
    """Establishes a connection to the MySQL database."""
    return mysql.connector.connect(**db_config)

def send_email(to_email, subject, body):
    """Sends an email using the configured SMTP server."""
    sender = os.getenv("EMAIL_USER")
    password = os.getenv("EMAIL_PASS")

    msg = MIMEText(body, "html")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = to_email

    try:
        # Use your actual SMTP server settings here (e.g., if using Gmail)
        with smtplib.SMTP("smtp.gmail.com", 587) as server:
            server.starttls()
            server.login(sender, password)
            server.send_message(msg)
        print("✅ Email sent successfully")
    except Exception as e:
        print("❌ Email sending failed:", e)

# =========================
# Gemini AI for Suggestions
# =========================
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-flash")

def generate_healthy_suggestion(meal_name):
    """Generates a short, healthy eating suggestion using Gemini API."""
    try:
        # Ensure API key is configured and not None
        if not os.getenv("GEMINI_API_KEY"):
            return "API key missing for suggestions."
            
        prompt = f"Give a short healthy eating suggestion related to {meal_name}. Limit to 2 lines."
        response = model.generate_content(prompt)
        return response.text.strip() if response else "Eat balanced and fresh foods."
    except Exception as e:
        print(f"❌ Error generating suggestion: {e}")
        return "Eat balanced and fresh foods."

# =========================
# Routes
# =========================

@app.route('/')
def home():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

# --- User Registration ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name')
        email = request.form.get('email')
        password = request.form.get('password')

        if not (name and email and password):
            flash("All fields are required!", "warning")
            return redirect(url_for('register'))

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor()
            
            # Storing plain password in password_hash field as per original logic (NOT SECURE)
            cur.execute(
                "INSERT INTO user (username, email, password_hash) VALUES (%s, %s, %s)", 
                (name, email, password) 
            )
            con.commit()
            flash("Registration successful! Please login.", "success")
            return redirect(url_for('login'))
        except mysql.connector.IntegrityError:
            flash("Email or Username already exists!", "danger")
            return redirect(url_for('register'))
        except Exception as e:
            flash(f"An error occurred: {e}", "danger")
            return redirect(url_for('register'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('register.html')

# --- User Login ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor(dictionary=True)
            # ⚠️ WARNING: This query checks for plain-text password, which is highly INSECURE.
            cur.execute(
                "SELECT id, email FROM user WHERE email=%s AND password_hash=%s", 
                (email, password)
            )
            user = cur.fetchone()
            
            if user:
                session['user_id'] = user['id']
                session['user_email'] = user['email']
                # 🎉 Successful login, redirects to dashboard
                return redirect(url_for('dashboard')) 
            else:
                flash("Invalid email or password!", "danger")
                return redirect(url_for('login'))
        except Exception as e:
            flash(f"An error occurred: {e}", "danger")
            return redirect(url_for('login'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('login.html')

# --- Dashboard ---
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        
        schedule_data = {}
        today = datetime.now()
        
        # Fetch meal schedule for the next 7 days
        for i in range(7):
            date = today + timedelta(days=i)
            day_str = date.strftime('%Y-%m-%d')
            
            # Format the display date
            day_display = date.strftime('%A, %b %d') 
            
            schedule_data[day_str] = {
                'display_date': day_display,
                'meals': []
            }
            
            # Using the DATETIME column 'meal_time' for scheduling
            cur.execute("""
                SELECT s.meal_type, s.meal_time, r.title, r.id AS recipe_id
                FROM schedule s
                JOIN recipe r ON s.recipe_id = r.id
                WHERE s.user_id = %s AND DATE(s.meal_time) = %s
                ORDER BY s.meal_time
            """, (session['user_id'], day_str))
            
            day_meals = cur.fetchall()
            for meal in day_meals:
                meal['time_formatted'] = meal['meal_time'].strftime('%I:%M %p') if meal['meal_time'] else "N/A"
                meal['suggestion'] = generate_healthy_suggestion(meal['title'])
                schedule_data[day_str]['meals'].append(meal)
        
        return render_template('dashboard.html', schedule_data=schedule_data)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('login'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Add Recipe ---
@app.route('/add_recipe', methods=['GET', 'POST'])
def add_recipe():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        title = request.form.get('title')
        directions = request.form.get('directions')
        ingredients = request.form.getlist('ingredient')
        quantities = request.form.getlist('quantity')
        units = request.form.getlist('unit')

        con = None
        cur = None
        try:
            con = get_db_connection()
            cur = con.cursor()
            
            cur.execute("INSERT INTO recipe (user_id, title, directions) VALUES (%s, %s, %s)",
                        (session['user_id'], title, directions))
            recipe_id = cur.lastrowid
    
            for i in range(len(ingredients)):
                if ingredients[i].strip():
                    cur.execute("INSERT INTO ingredient (recipe_id, name, quantity, unit) VALUES (%s, %s, %s, %s)",
                                 (recipe_id, ingredients[i], quantities[i], units[i]))
    
            con.commit()
            flash("Recipe added successfully!", "success")
            return redirect(url_for('view_recipes'))
        except Exception as e:
            if con:
                con.rollback()
            flash(f"Error adding recipe: {e}", "danger")
            return redirect(url_for('add_recipe'))
        finally:
            if cur:
                cur.close()
            if con:
                con.close()
            
    return render_template('add_recipe.html')

# --- View Recipes ---
@app.route('/view_recipes')
def view_recipes():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("SELECT id, title, directions FROM recipe WHERE user_id=%s", (session['user_id'],))
        recipes = cur.fetchall()
        
        # Fetch ingredients for each recipe
        for recipe in recipes:
            cur.execute("SELECT name, quantity, unit FROM ingredient WHERE recipe_id=%s", (recipe['id'],))
            recipe['ingredients'] = cur.fetchall()
        
        return render_template('view_recipes.html', recipes=recipes)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Schedule Meals ---
@app.route('/schedule_meal', methods=['GET', 'POST'])
def schedule_meal():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("SELECT id, title FROM recipe WHERE user_id=%s", (session['user_id'],))
        recipes = cur.fetchall()

        if request.method == 'POST':
            # Combined date and time into a single DATETIME object
            date = request.form.get('date')
            time = request.form.get('time')
            meal_time_str = f"{date} {time}:00"
            
            meal_type = request.form.get('meal_type')
            recipe_id = request.form.get('recipe_id')

            try:
                # Insert into schedule using the combined meal_time
                cur.execute(
                    "INSERT INTO schedule (user_id, day, meal_type, meal_time, recipe_id) VALUES (%s, %s, %s, %s, %s)",
                    (session['user_id'], datetime.strptime(date, '%Y-%m-%d').strftime('%A'), meal_type, meal_time_str, recipe_id)
                )
                con.commit()
                flash("Meal scheduled successfully!", "success")
                return redirect(url_for('dashboard'))
            except Exception as e:
                con.rollback()
                flash(f"Error scheduling meal: {e}", "danger")
                return redirect(url_for('schedule_meal'))
        
        # For GET request
        today_date = datetime.now().strftime('%Y-%m-%d')
        return render_template('schedule_meal.html', recipes=recipes, today_date=today_date)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# --- Grocery List View (Automatic Aggregation) ---
@app.route('/grocery_list')
def grocery_list():
    if 'user_id' not in session:
        return redirect(url_for('login'))

    con = None
    cur = None
    try:
        # This query automatically aggregates all ingredients from all currently scheduled meals
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        cur.execute("""
            SELECT 
                i.name, 
                i.unit,
                SUM(CAST(i.quantity AS DECIMAL(10,2))) AS total_qty
            FROM ingredient i
            JOIN recipe r ON i.recipe_id = r.id
            JOIN schedule s ON s.recipe_id = r.id
            WHERE s.user_id = %s
            GROUP BY i.name, i.unit
            ORDER BY i.name
        """, (session['user_id'],))
        grocery = cur.fetchall()
        
        return render_template('grocery_list.html', grocery=grocery)
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()

# 🥗 --- Healthy Diet Suggestions (New Route) --- 🥗
@app.route('/healthy_diet')
def healthy_diet():
    """Renders the dedicated page for healthy diet tips and suggestions."""
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    # Renders the new HTML template
    return render_template('healthy_diet.html')
# ------------------------------------------------

# --- Daily Reminder Logic (Simplified/Placeholder) ---
@app.route('/send_daily_reminders_manual') 
def send_daily_reminders_manual():
    # Only run if user is logged in
    if 'user_id' not in session:
        flash("Please log in to check reminders.", "info")
        return redirect(url_for('login'))

    user_email = session.get('user_email')
    
    con = None
    cur = None
    try:
        con = get_db_connection()
        cur = con.cursor(dictionary=True)
        
        # Check for today's scheduled meals or reminders from the queue
        cur.execute("""
            SELECT s.meal_type, r.title, s.meal_time
            FROM schedule s
            JOIN recipe r ON s.recipe_id = r.id
            WHERE s.user_id = %s AND DATE(s.meal_time) = CURDATE()
            ORDER BY s.meal_time
        """, (session['user_id'],))
        meals = cur.fetchall()
        
        if meals and user_email:
            body = "<h3>Good Morning!</h3><p>Here's your meal plan for today:</p><ul>"
            for m in meals:
                suggestion = generate_healthy_suggestion(m['title'])
                time_str = m['meal_time'].strftime('%I:%M %p')
                body += f"<li><b>{m['meal_type'].capitalize()} at {time_str}:</b> {m['title']}<br><i>{suggestion}</i></li>"
            body += "</ul><p>Stay healthy and hydrated! 🌿</p>"
            
            send_email(user_email, "🍽 Your Meal Plan Reminder", body)
            flash("Manual reminder email sent (check console for success/fail).", "success")
        else:
            flash("No meals scheduled for today or email missing.", "info")
        
        return redirect(url_for('dashboard'))
    
    except Exception as e:
        flash(f"An error occurred: {e}", "danger")
        return redirect(url_for('dashboard'))
    finally:
        if cur:
            cur.close()
        if con:
            con.close()


# --- Logout ---
@app.route('/logout')
def logout():
    session.clear()
    flash("Logged out successfully!", "info")
    return redirect(url_for('login'))

# =========================
# Run App
# =========================
if __name__ == '__main__':
    # Setting use_reloader=False stops the app from running the reminder logic twice on startup
    app.run(debug=True)