"""
Blood Bank Management System - Improved Version
Enhanced with error handling, validation, security, and clean architecture
"""

import sqlite3
import webbrowser
import threading
import http.server
import socketserver
import json
import logging
import os
import re
from datetime import datetime
from urllib.parse import urlparse, parse_qs
from typing import Optional, Dict, List, Tuple

# ============================================================================
# LOGGING CONFIGURATION
# ============================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================================================
# CONFIGURATION & CONSTANTS
# ============================================================================
DB_PATH = 'bloodbank.db'
PORT = 8000
VALID_BLOOD_GROUPS = {'A+', 'A-', 'B+', 'B-', 'O+', 'O-', 'AB+', 'AB-'}
MAX_UNITS = 100
MIN_UNITS = 1
MAX_PAYLOAD_SIZE = 10000  # 10KB


# ============================================================================
# INPUT VALIDATION
# ============================================================================
def validate_blood_group(blood_group: str) -> bool:
    """Validate blood group format"""
    if not blood_group or not isinstance(blood_group, str):
        return False
    return blood_group.strip().upper() in VALID_BLOOD_GROUPS


def validate_units(units: int) -> bool:
    """Validate units quantity"""
    try:
        u = int(units)
        return MIN_UNITS <= u <= MAX_UNITS
    except (ValueError, TypeError):
        return False


def validate_name(name: str) -> bool:
    """Validate donor name"""
    if not name or not isinstance(name, str):
        return False
    name = name.strip()
    return 2 <= len(name) <= 100 and bool(re.match(r'^[a-zA-Z\s]+$', name))


def validate_phone(phone: str) -> bool:
    """Validate phone number"""
    if not phone:  # Optional field
        return True
    phone = phone.strip()
    return 7 <= len(phone) <= 15 and bool(re.match(r'^[\d\s\-\+]+$', phone))


def sanitize_output(text: str) -> str:
    """Escape HTML characters to prevent XSS"""
    if not isinstance(text, str):
        return str(text)
    return (text.replace('&', '&amp;')
                 .replace('<', '&lt;')
                 .replace('>', '&gt;')
                 .replace('"', '&quot;')
                 .replace("'", '&#x27;'))


# ============================================================================
# DATABASE OPERATIONS
# ============================================================================
def init_db() -> None:
    """Initialize database with proper error handling"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        # Create donors table
        c.execute('''CREATE TABLE IF NOT EXISTS donors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            blood_group TEXT NOT NULL,
            units INTEGER NOT NULL CHECK(units >= 1 AND units <= 100),
            phone TEXT,
            created_at TEXT NOT NULL
        )''')

        # Create blood_stock table
        c.execute('''CREATE TABLE IF NOT EXISTS blood_stock (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            blood_group TEXT UNIQUE NOT NULL,
            units INTEGER NOT NULL DEFAULT 0 CHECK(units >= 0)
        )''')

        # Initialize blood groups in stock table if empty
        c.execute('SELECT COUNT(*) FROM blood_stock')
        if c.fetchone()[0] == 0:
            for group in VALID_BLOOD_GROUPS:
                c.execute('INSERT INTO blood_stock (blood_group, units) VALUES (?, ?)',
                         (group, 0))
            logger.info("Initialized blood stock with all blood groups")

        conn.commit()
        logger.info("Database initialized successfully")
    except sqlite3.Error as e:
        logger.error(f"Database initialization error: {e}")
        raise
    finally:
        conn.close()


def add_donor(name: str, blood_group: str, units: int, phone: str = "") -> Tuple[bool, Optional[str]]:
    """
    Add a new donor with validation
    Returns: (success: bool, error_message: Optional[str])
    """
    # Validate inputs
    if not validate_name(name):
        return False, "Invalid name (2-100 characters, letters only)"
    if not validate_blood_group(blood_group):
        return False, f"Invalid blood group. Valid groups: {', '.join(sorted(VALID_BLOOD_GROUPS))}"
    if not validate_units(units):
        return False, f"Units must be between {MIN_UNITS} and {MAX_UNITS}"
    if not validate_phone(phone):
        return False, "Invalid phone number"

    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        # Insert donor
        c.execute(
            "INSERT INTO donors (name, blood_group, units, phone, created_at) VALUES (?, ?, ?, ?, ?)",
            (name.strip(), blood_group.upper(), units, phone.strip(), 
             datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )

        # Update blood stock
        c.execute("SELECT units FROM blood_stock WHERE blood_group = ?", (blood_group.upper(),))
        result = c.fetchone()

        if result:
            c.execute("UPDATE blood_stock SET units = units + ? WHERE blood_group = ?",
                     (units, blood_group.upper()))
        else:
            c.execute("INSERT INTO blood_stock (blood_group, units) VALUES (?, ?)",
                     (blood_group.upper(), units))

        conn.commit()
        logger.info(f"Donor added: {name} ({blood_group.upper()})")
        return True, None

    except sqlite3.Error as e:
        logger.error(f"Database error while adding donor: {e}")
        return False, "Database error"
    finally:
        conn.close()


def get_stock() -> List[Dict[str, any]]:
    """Get current blood stock"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute("SELECT blood_group, units FROM blood_stock ORDER BY blood_group")
        stock = [{"blood_group": row[0], "units": row[1]} for row in c.fetchall()]
        return stock
    except sqlite3.Error as e:
        logger.error(f"Database error while fetching stock: {e}")
        return []
    finally:
        conn.close()


def search_donors(query: str) -> List[Dict[str, any]]:
    """Search donors by name or blood group"""
    if not query or not isinstance(query, str):
        return []

    query = query.strip()
    if len(query) < 2:
        return []

    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute(
            "SELECT id, name, blood_group, units, phone, created_at FROM donors "
            "WHERE name LIKE ? OR blood_group LIKE ? "
            "ORDER BY created_at DESC LIMIT 50",
            (f'%{query}%', f'%{query}%')
        )
        donors = [
            {
                "id": row[0],
                "name": sanitize_output(row[1]),
                "blood_group": row[2],
                "units": row[3],
                "phone": sanitize_output(row[4]) if row[4] else "N/A",
                "created_at": row[5]
            }
            for row in c.fetchall()
        ]
        return donors
    except sqlite3.Error as e:
        logger.error(f"Database error while searching donors: {e}")
        return []
    finally:
        conn.close()


def request_blood(blood_group: str, units: int) -> Tuple[bool, Optional[str]]:
    """
    Request blood units
    Returns: (success: bool, error_message: Optional[str])
    """
    if not validate_blood_group(blood_group):
        return False, "Invalid blood group"
    if not validate_units(units):
        return False, "Invalid units"

    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()

        c.execute("SELECT units FROM blood_stock WHERE blood_group = ?", (blood_group.upper(),))
        result = c.fetchone()

        if result and result[0] >= units:
            c.execute("UPDATE blood_stock SET units = units - ? WHERE blood_group = ?",
                     (units, blood_group.upper()))
            conn.commit()
            logger.info(f"Blood requested: {units} units of {blood_group.upper()}")
            return True, None
        else:
            available = result[0] if result else 0
            return False, f"Insufficient stock. Available: {available} units"

    except sqlite3.Error as e:
        logger.error(f"Database error while requesting blood: {e}")
        return False, "Database error"
    finally:
        conn.close()


# ============================================================================
# HTTP HANDLER
# ============================================================================
class BloodBankHandler(http.server.SimpleHTTPRequestHandler):
    """HTTP request handler with error handling"""

    def do_GET(self):
        """Handle GET requests"""
        try:
            parsed_path = urlparse(self.path)

            if parsed_path.path == '/':
                self.send_html()
            elif parsed_path.path == '/api/stock':
                self.send_json({"data": get_stock(), "error": None})
            elif parsed_path.path.startswith('/api/search'):
                query = parse_qs(parsed_path.query).get('q', [''])[0]
                donors = search_donors(query)
                self.send_json({"data": donors, "error": None})
            else:
                self.send_404()
        except Exception as e:
            logger.error(f"Error in do_GET: {e}")
            self.send_error_response(500, "Internal server error")

    def do_POST(self):
        """Handle POST requests"""
        try:
            if self.path == '/api/add_donor':
                self.handle_add_donor()
            elif self.path == '/api/request_blood':
                self.handle_request_blood()
            else:
                self.send_404()
        except Exception as e:
            logger.error(f"Error in do_POST: {e}")
            self.send_error_response(500, "Internal server error")

    def handle_add_donor(self):
        """Handle add donor request"""
        try:
            content_length = int(self.headers.get('Content-Length', 0))

            # Validate payload size
            if content_length > MAX_PAYLOAD_SIZE:
                self.send_error_response(413, "Payload too large")
                return

            if content_length == 0:
                self.send_error_response(400, "Empty request body")
                return

            # Read and parse request
            post_data = self.rfile.read(content_length)
            try:
                data = json.loads(post_data)
            except json.JSONDecodeError:
                self.send_error_response(400, "Invalid JSON")
                return

            # Validate required fields
            required_fields = ['name', 'blood_group', 'units']
            if not all(field in data for field in required_fields):
                self.send_error_response(400, f"Missing required fields: {', '.join(required_fields)}")
                return

            # Attempt to add donor
            success, error = add_donor(
                data['name'],
                data['blood_group'],
                data.get('units', 1),
                data.get('phone', '')
            )

            if success:
                self.send_json({"success": True, "message": "Donor added successfully"})
            else:
                self.send_error_response(400, error)

        except Exception as e:
            logger.error(f"Error in handle_add_donor: {e}")
            self.send_error_response(500, "Internal server error")

    def handle_request_blood(self):
        """Handle blood request"""
        try:
            content_length = int(self.headers.get('Content-Length', 0))

            if content_length > MAX_PAYLOAD_SIZE:
                self.send_error_response(413, "Payload too large")
                return

            if content_length == 0:
                self.send_error_response(400, "Empty request body")
                return

            # Read and parse request
            post_data = self.rfile.read(content_length)
            try:
                data = json.loads(post_data)
            except json.JSONDecodeError:
                self.send_error_response(400, "Invalid JSON")
                return

            # Validate required fields
            if 'blood_group' not in data or 'units' not in data:
                self.send_error_response(400, "Missing blood_group or units")
                return

            # Attempt to request blood
            success, error = request_blood(data['blood_group'], data.get('units', 1))

            if success:
                self.send_json({"success": True, "message": "Blood requested successfully"})
            else:
                self.send_error_response(400, error)

        except Exception as e:
            logger.error(f"Error in handle_request_blood: {e}")
            self.send_error_response(500, "Internal server error")

    def send_html(self):
        """Send HTML response"""
        html_content = get_html_content()
        try:
            self.send_response(200)
            self.send_header('Content-type', 'text/html; charset=utf-8')
            self.send_header('Cache-Control', 'no-cache, no-store, must-revalidate')
            self.end_headers()
            self.wfile.write(html_content.encode('utf-8'))
        except Exception as e:
            logger.error(f"Error sending HTML: {e}")

    def send_json(self, data: dict):
        """Send JSON response"""
        try:
            self.send_response(200)
            self.send_header('Content-type', 'application/json; charset=utf-8')
            self.send_header('Access-Control-Allow-Origin', 'http://localhost:8000')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
            self.end_headers()
            self.wfile.write(json.dumps(data).encode('utf-8'))
        except Exception as e:
            logger.error(f"Error sending JSON: {e}")

    def send_error_response(self, status_code: int, message: str):
        """Send error response"""
        try:
            self.send_response(status_code)
            self.send_header('Content-type', 'application/json; charset=utf-8')
            self.end_headers()
            self.wfile.write(json.dumps({"success": False, "error": message}).encode('utf-8'))
        except Exception as e:
            logger.error(f"Error sending error response: {e}")

    def send_404(self):
        """Send 404 response"""
        try:
            self.send_response(404)
            self.send_header('Content-type', 'application/json; charset=utf-8')
            self.end_headers()
            self.wfile.write(json.dumps({"error": "Not found"}).encode('utf-8'))
        except Exception as e:
            logger.error(f"Error sending 404: {e}")

    def log_message(self, format, *args):
        """Override to use custom logger"""
        logger.info(format % args)


# ============================================================================
# HTML CONTENT
# ============================================================================
def get_html_content() -> str:
    """Return HTML content for the web interface"""
    return """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Blood Bank Management System</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }

        body {
            font-family: 'Segoe UI', Arial, sans-serif;
            background: linear-gradient(135deg, #ff6b6b, #4ecdc4);
            min-height: 100vh;
            padding: 20px;
        }

        .container {
            max-width: 1100px;
            margin: auto;
            background: rgba(255, 255, 255, 0.95);
            padding: 30px;
            border-radius: 25px;
            box-shadow: 0 25px 50px rgba(0, 0, 0, 0.15);
        }

        h1 {
            color: #c62828;
            text-align: center;
            margin-bottom: 30px;
            font-size: 2.8em;
            text-shadow: 2px 2px 4px rgba(0, 0, 0, 0.1);
        }

        h2 {
            color: #333;
            border-bottom: 4px solid #d32f2f;
            padding-bottom: 15px;
            margin: 35px 0 20px 0;
            font-size: 1.8em;
        }

        section {
            background: white;
            margin: 25px 0;
            padding: 30px;
            border-radius: 20px;
            box-shadow: 0 10px 30px rgba(0, 0, 0, 0.1);
        }

        .form-row {
            display: flex;
            gap: 15px;
            flex-wrap: wrap;
            align-items: end;
        }

        .form-group {
            flex: 1;
            min-width: 200px;
            margin-bottom: 15px;
        }

        input {
            width: 100%;
            padding: 15px;
            border: 3px solid #ecf0f1;
            border-radius: 12px;
            font-size: 16px;
            transition: all 0.3s;
            background: #fafbfc;
        }

        input:focus {
            outline: none;
            border-color: #d32f2f;
            box-shadow: 0 0 20px rgba(211, 47, 47, 0.2);
        }

        button {
            background: linear-gradient(45deg, #d32f2f, #b71c1c);
            color: white;
            border: none;
            padding: 15px 30px;
            border-radius: 12px;
            font-size: 16px;
            font-weight: bold;
            cursor: pointer;
            transition: all 0.3s;
            margin: 5px;
        }

        button:hover:not(:disabled) {
            transform: translateY(-3px);
            box-shadow: 0 12px 30px rgba(211, 47, 47, 0.4);
        }

        button:disabled {
            opacity: 0.6;
            cursor: not-allowed;
        }

        .stock-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 20px;
            margin-top: 20px;
        }

        .stock-card {
            background: linear-gradient(135deg, #e8f5e8, #c8e6c9);
            padding: 25px;
            border-radius: 15px;
            text-align: center;
            box-shadow: 0 10px 25px rgba(0, 0, 0, 0.1);
        }

        .stock-group {
            font-size: 1.8em;
            color: #2e7d32;
            margin-bottom: 10px;
        }

        .stock-units {
            font-size: 3em;
            color: #d32f2f;
            font-weight: bold;
        }

        .search-bar {
            display: flex;
            gap: 15px;
            margin-bottom: 20px;
            flex-wrap: wrap;
        }

        #searchResults {
            max-height: 350px;
            overflow-y: auto;
        }

        .donor-card {
            background: linear-gradient(135deg, #e3f2fd, #bbdefb);
            padding: 20px;
            margin: 12px 0;
            border-radius: 12px;
            border-left: 6px solid #2196f3;
        }

        .status {
            padding: 20px;
            border-radius: 12px;
            margin: 20px 0;
            font-weight: bold;
            text-align: center;
            font-size: 1.1em;
        }

        .success {
            background: #c8e6c9;
            color: #2e7d32;
            border: 2px solid #2e7d32;
        }

        .error {
            background: #ffcdd2;
            color: #c62828;
            border: 2px solid #c62828;
        }

        @media (max-width: 768px) {
            .container {
                padding: 20px;
                margin: 10px;
            }

            .form-row {
                flex-direction: column;
                align-items: stretch;
            }
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🏥 Blood Bank Management System</h1>

        <section>
            <h2>➕ Add New Donor</h2>
            <form id="donorForm">
                <div class="form-row">
                    <div class="form-group">
                        <input type="text" id="name" placeholder="Full Name *" required>
                    </div>
                    <div class="form-group">
                        <input type="text" id="blood_group" placeholder="Blood Group (A+, B-, O+ etc.) *" required>
                    </div>
                </div>
                <div class="form-row">
                    <div class="form-group">
                        <input type="number" id="units" placeholder="Units (1-100)" value="1" min="1" max="100" required>
                    </div>
                    <div class="form-group">
                        <input type="tel" id="phone" placeholder="Phone Number">
                    </div>
                </div>
                <button type="submit">➕ Add Donor</button>
            </form>
            <div id="donorStatus"></div>
        </section>

        <section>
            <h2>💉 Current Blood Stock</h2>
            <div id="stockList" class="stock-grid"></div>
        </section>

        <section>
            <h2>🔍 Search Donors</h2>
            <div class="search-bar">
                <input type="text" id="searchInput" placeholder="Search by name or blood group...">
                <button onclick="searchDonors()">Search</button>
                <button onclick="clearSearch()">Clear</button>
            </div>
            <div id="searchResults"></div>
        </section>

        <section>
            <h2>🩸 Request Blood</h2>
            <form id="requestForm">
                <div class="form-row">
                    <div class="form-group">
                        <input type="text" id="req_group" placeholder="Required Blood Group *" required>
                    </div>
                    <div class="form-group">
                        <input type="number" id="req_units" placeholder="Units Needed" value="1" min="1" max="10" required>
                    </div>
                </div>
                <button type="submit">🩸 Request Blood</button>
            </form>
            <div id="requestStatus"></div>
        </section>
    </div>

    <script>
        let stockCache = [];

        // API helper with improved error handling
        async function api(url, options = {}) {
            const controller = new AbortController();
            const timeout = setTimeout(() => controller.abort(), 10000);

            try {
                const res = await fetch(url, {
                    signal: controller.signal,
                    ...options
                });

                clearTimeout(timeout);

                if (!res.ok) {
                    const errorData = await res.json().catch(() => ({}));
                    throw new Error(errorData.error || `HTTP ${res.status}`);
                }

                return await res.json();
            } catch (err) {
                clearTimeout(timeout);
                throw err instanceof Error ? err : new Error('Network error');
            }
        }

        // Load stock data
        async function loadStock() {
            try {
                const response = await api('/api/stock');
                if (response.data) {
                    stockCache = response.data;
                    displayStock();
                }
            } catch (err) {
                console.error('Error loading stock:', err);
                stockCache = [];
                displayStock();
            }
        }

        // Display stock
        function displayStock() {
            document.getElementById('stockList').innerHTML = stockCache.map(s => `
                <div class="stock-card">
                    <div class="stock-group">${s.blood_group}</div>
                    <div class="stock-units">${s.units}</div>
                    <div style="color: #666; font-size: 1.1em;">units available</div>
                </div>
            `).join('') || '<div style="grid-column: 1 / -1; text-align: center; color: #999; padding: 40px;">No stock data</div>';
        }

        // Add donor form handler
        document.getElementById('donorForm').onsubmit = async (e) => {
            e.preventDefault();

            const btn = e.target.querySelector('button');
            const status = document.getElementById('donorStatus');
            const data = {
                name: document.getElementById('name').value,
                blood_group: document.getElementById('blood_group').value,
                units: +document.getElementById('units').value,
                phone: document.getElementById('phone').value
            };

            btn.disabled = true;
            btn.textContent = '⏳ Adding...';
            status.textContent = 'Adding donor...';
            status.className = 'status';

            try {
                await api('/api/add_donor', {
                    method: 'POST',
                    body: JSON.stringify(data)
                });

                status.innerHTML = '✅ Donor added successfully!';
                status.className = 'status success';
                e.target.reset();
                setTimeout(loadStock, 1000);
            } catch (err) {
                status.innerHTML = `❌ ${err.message}`;
                status.className = 'status error';
            }

            btn.disabled = false;
            btn.textContent = '➕ Add Donor';
            setTimeout(() => (status.textContent = ''), 5000);
        };

        // Request blood form handler
        document.getElementById('requestForm').onsubmit = async (e) => {
            e.preventDefault();

            const status = document.getElementById('requestStatus');
            const data = {
                blood_group: document.getElementById('req_group').value,
                units: +document.getElementById('req_units').value
            };

            status.textContent = 'Processing request...';
            status.className = 'status';

            try {
                const result = await api('/api/request_blood', {
                    method: 'POST',
                    body: JSON.stringify(data)
                });

                if (result.success) {
                    status.innerHTML = `✅ ${data.units} units of ${data.blood_group} requested!`;
                    status.className = 'status success';
                    e.target.reset();
                    setTimeout(loadStock, 800);
                } else {
                    status.innerHTML = `❌ ${result.error}`;
                    status.className = 'status error';
                }
            } catch (err) {
                status.innerHTML = `❌ ${err.message}`;
                status.className = 'status error';
            }

            setTimeout(() => (status.textContent = ''), 5000);
        };

        // Search donors
        async function searchDonors() {
            const q = document.getElementById('searchInput').value.trim();

            if (!q) return;

            try {
                const response = await api(`/api/search?q=${encodeURIComponent(q)}`);
                const donors = response.data || [];

                document.getElementById('searchResults').innerHTML = donors.map(d => `
                    <div class="donor-card">
                        <strong>${d.name}</strong> | <span style="color: #d32f2f; font-size: 1.2em;">${d.blood_group}</span><br>
                        ${d.units} units | ${d.phone} | ${d.created_at}
                    </div>
                `).join('') || '<div class="donor-card">No donors found</div>';
            } catch (err) {
                document.getElementById('searchResults').innerHTML = `<div class="donor-card">❌ Search failed: ${err.message}</div>`;
            }
        }

        // Clear search
        function clearSearch() {
            document.getElementById('searchInput').value = '';
            document.getElementById('searchResults').innerHTML = '';
        }

        // Search on Enter key
        document.getElementById('searchInput').onkeypress = (e) => {
            if (e.key === 'Enter') searchDonors();
        };

        // Load stock on page load
        window.onload = loadStock;
    </script>
</body>
</html>
    """


# ============================================================================
# MAIN EXECUTION
# ============================================================================
def main():
    """Main application entry point"""
    try:
        logger.info("Initializing Blood Bank Database...")
        init_db()
        logger.info("✅ Database ready!")

        # Create and start server
        with socketserver.TCPServer(("", PORT), BloodBankHandler) as httpd:
            logger.info(f"🏥 Blood Bank app running at http://localhost:{PORT}")
            logger.info("Press Ctrl+C to stop")

            # Auto-open browser
            url = f"http://localhost:{PORT}"
            threading.Timer(1.25, lambda: webbrowser.open(url)).start()

            try:
                httpd.serve_forever()
            except KeyboardInterrupt:
                logger.info("\n✅ Blood Bank stopped. Data saved in bloodbank.db")

    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise


if __name__ == "__main__":
    main()
