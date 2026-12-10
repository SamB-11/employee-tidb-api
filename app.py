import os
import json
from contextlib import asynccontextmanager
from pathlib import Path
import certifi
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from openai import OpenAI
import mysql.connector

# Load .env locally if present; Render uses its own Environment Variables
env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path, override=True)

# Clean TIDB_HOST automatically so https:// or trailing slashes never break it
raw_host = os.getenv("TIDB_HOST", "").strip()
clean_host = raw_host.replace("https://", "").replace("http://", "").rstrip("/")

db_config = {
    "host": clean_host,
    "port": int(os.getenv("TIDB_PORT", 4000)),
    "user": os.getenv("TIDB_USER", "").strip(),
    "password": os.getenv("TIDB_PASSWORD", "").strip(),
    "database": os.getenv("TIDB_DATABASE", "employee_db").strip(),
    "ssl_verify_identity": True,
    "ssl_ca": certifi.where()
}

# Initialize OpenAI-compatible client for Capgemini Generative Engine
ai_client = OpenAI(
    api_key=os.getenv("GENAI_API_KEY", "").strip(),
    base_url=os.getenv("GENAI_BASE_URL", "https://capgemini.com").strip()
)
GENAI_MODEL = os.getenv("GENAI_MODEL", "amazon.nova-lite-v1:0").strip()

def get_db_connection():
    if not db_config["host"] or not db_config["user"] or not db_config["password"]:
        raise RuntimeError("Missing TIDB_HOST, TIDB_USER, or TIDB_PASSWORD in environment variables.")
    return mysql.connector.connect(**db_config)

def init_db():
    init_config = db_config.copy()
    db_name = init_config.pop("database")
    conn = mysql.connector.connect(**init_config)
    cursor = conn.cursor()
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{db_name}`")
    cursor.execute(f"USE `{db_name}`")
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS employees (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            age INT NOT NULL,
            salary DECIMAL(10, 2) NOT NULL,
            designation VARCHAR(100) NOT NULL
        )
    """)
    conn.commit()
    cursor.close()
    conn.close()

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="Employee Management API", lifespan=lifespan)

class Employee(BaseModel):
    name: str
    age: int
    salary: float
    designation: str

class ChatRequest(BaseModel):
    prompt: str

@app.get("/", tags=["Frontend"])
def serve_frontend():
    return FileResponse(Path(__file__).parent / "index.html")

@app.get("/employees", tags=["Employees"])
def get_all_employees():
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT id, name, age, salary, designation FROM employees")
        employees = cursor.fetchall()
        cursor.close()
        conn.close()
        return employees
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/employees/{emp_id}", tags=["Employees"])
def get_employee(emp_id: int):
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT id, name, age, salary, designation FROM employees WHERE id = %s", (emp_id,))
        employee = cursor.fetchone()
        cursor.close()
        conn.close()
        if not employee:
            raise HTTPException(status_code=404, detail="Employee not found")
        return employee
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/employees", tags=["Employees"])
def add_employee(emp: Employee):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        sql = "INSERT INTO employees (name, age, salary, designation) VALUES (%s, %s, %s, %s)"
        cursor.execute(sql, (emp.name, emp.age, emp.salary, emp.designation))
        conn.commit()
        new_id = cursor.lastrowid
        cursor.close()
        conn.close()
        return {"id": new_id, "message": "Employee added successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.put("/employees/{emp_id}", tags=["Employees"])
def update_employee(emp_id: int, emp: Employee):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        sql = """
            UPDATE employees 
            SET name = %s, age = %s, salary = %s, designation = %s 
            WHERE id = %s
        """
        cursor.execute(sql, (emp.name, emp.age, emp.salary, emp.designation, emp_id))
        conn.commit()
        updated = cursor.rowcount
        cursor.close()
        conn.close()
        if updated == 0:
            raise HTTPException(status_code=404, detail="Employee not found")
        return {"message": f"Employee {emp_id} updated successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/employees/{emp_id}", tags=["Employees"])
def delete_employee(emp_id: int):
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM employees WHERE id = %s", (emp_id,))
        conn.commit()
        deleted = cursor.rowcount
        cursor.close()
        conn.close()
        if deleted == 0:
            raise HTTPException(status_code=404, detail="Employee not found")
        return {"message": f"Employee {emp_id} deleted successfully"}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/chat", tags=["AI Assistant"])
def chat_with_db(req: ChatRequest):
    if not os.getenv("GENAI_API_KEY"):
        raise HTTPException(status_code=500, detail="GENAI_API_KEY is not configured.")
    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT id, name, age, salary, designation FROM employees")
        employees = cursor.fetchall()
        cursor.close()
        conn.close()

        # Convert Decimal salary to real float numbers (not text strings)
        for emp in employees:
            emp["salary"] = float(emp["salary"])

        # Pre-calculate exact stats in Python so the AI never guesses math/sorting
        if employees:
            highest_paid = max(employees, key=lambda x: x["salary"])
            lowest_paid = min(employees, key=lambda x: x["salary"])
            total_payroll = sum(e["salary"] for e in employees)
            avg_age = round(sum(e["age"] for e in employees) / len(employees), 1)
            oldest = max(employees, key=lambda x: x["age"])
            youngest = min(employees, key=lambda x: x["age"])

            stats_summary = {
                "total_employees": len(employees),
                "total_payroll": total_payroll,
                "average_age": avg_age,
                "highest_paid_employee": highest_paid,
                "lowest_paid_employee": lowest_paid,
                "oldest_employee": oldest,
                "youngest_employee": youngest
            }
        else:
            stats_summary = {"total_employees": 0}

        db_context = json.dumps({
            "verified_statistics": stats_summary,
            "all_employees": employees
        })

        system_prompt = (
            "You are an accurate HR & Employee Database Assistant. "
            "Answer the user's question using ONLY the verified statistics and live employee records below. "
            "Trust 'verified_statistics' for any highest, lowest, total, or average questions. "
            "Format currency in INR (₹) unless asked otherwise. Keep answers concise.\n\n"
            f"Database Context:\n{db_context}"
        )

        response = ai_client.chat.completions.create(
            model=GENAI_MODEL,
            temperature=0,  # Makes responses deterministic and factual
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": req.prompt}
            ]
        )
        return {"reply": response.choices[0].message.content}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
