import os
from contextlib import asynccontextmanager
from pathlib import Path
import certifi
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
import mysql.connector

# 1. Load .env locally if present; Render uses its own Environment Variables
env_path = Path(__file__).parent / ".env"
load_dotenv(dotenv_path=env_path, override=True)

# 2. Clean TIDB_HOST automatically so https:// or trailing slashes never break it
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

# 3. Clean FastAPI startup lifecycle
@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield

app = FastAPI(title="Employee Management API", lifespan=lifespan)

# Data structure for Swagger UI inputs
class Employee(BaseModel):
    name: str
    age: int
    salary: float
    designation: str

# Root health-check endpoint (useful for Render)
@app.get("/", tags=["Frontend"])
def serve_frontend():
    return FileResponse(Path(__file__).parent / "index.html")

# 1. GET ALL EMPLOYEES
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

# 2. GET ONE EMPLOYEE BY ID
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

# 3. ADD NEW EMPLOYEE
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

# 4. UPDATE EXISTING EMPLOYEE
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

# 5. DELETE EMPLOYEE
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
