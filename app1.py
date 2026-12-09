import os
from pathlib import Path
import gradio as gr
from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from langchain.agents import create_agent
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_community.utilities import SQLDatabase
from langchain_community.agent_toolkits import SQLDatabaseToolkit

# 1. Load environment variables
load_dotenv()
if not os.getenv("GOOGLE_API_KEY"):
    raise ValueError("GOOGLE_API_KEY not found. Add it to your .env file.")

# 2. Locate both SQLite database files
base_dir = Path(__file__).resolve().parent
users_db_path = base_dir / "dojo_users.db"
hr_db_path = base_dir / "hr_records.db"

if not users_db_path.exists() or not hr_db_path.exists():
    raise FileNotFoundError("Ensure both dojo_users.db and hr_records.db exist in the project folder.")

# 3. Create read-only engine and attach hr_records.db on every connection
engine = create_engine(f"sqlite:///{users_db_path.as_uri()}?mode=ro&uri=true")

@event.listens_for(engine, "connect")
def attach_hr_database(dbapi_connection, connection_record):
    cursor = dbapi_connection.cursor()
    hr_uri = f"{hr_db_path.as_uri()}?mode=ro"
    cursor.execute(f"ATTACH DATABASE '{hr_uri}' AS hr;")
    cursor.close()

db = SQLDatabase(engine=engine)

# Fetch schemas from both databases once at startup
MAIN_SCHEMA = db.get_table_info()
HR_SCHEMA = db.run("SELECT sql FROM hr.sqlite_master WHERE type='table';")

# 4. Initialize Gemini LLM
llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    temperature=0,
)

# 5. Keep ONLY sql_db_query for fast 2-call responses
toolkit = SQLDatabaseToolkit(db=db, llm=llm)
tools = [t for t in toolkit.get_tools() if t.name == "sql_db_query"]

# 6. System Instructions with both schemas and JOIN mapping
SYSTEM_PROMPT = f"""You are an HR & Employee Information Assistant connected to two read-only SQLite databases:
1. Primary database (`main` - dojo_users.db):
{MAIN_SCHEMA}

2. Attached HR database (`hr` - hr_records.db) — prefix its table as `hr.employee_hr_details`:
{HR_SCHEMA}

Relationship:
- Join the user table in `main` (`id`) with `hr.employee_hr_details` (`employee_ref_id`).

Domain Mappings:
- Shift-A = Morning shift
- Shift-B = Evening shift
- Shift-C = Night / Rotating shift
- General = Day / Admin shift

Rules:
1. Only run SELECT queries. Refuse any INSERT, UPDATE, DELETE, DROP, or ALTER requests.
2. Always prefix the HR table as `hr.employee_hr_details` in SQL queries.
3. Use case-insensitive matching (e.g., LIKE '%value%' or LOWER(col) = LOWER('value')) for text filters.
4. Format INR salaries cleanly (e.g., ₹42,000) and present multi-row results in Markdown tables.
5. Limit list queries to at most 10 rows using LIMIT 10 unless specified otherwise.
"""

# 7. Create Agent & Gradio UI
agent = create_agent(model=llm, tools=tools, system_prompt=SYSTEM_PROMPT)

def ask_chatbot(message, history):
    try:
        messages = [
            {"role": turn["role"], "content": turn["content"]}
            for turn in history[-6:]
        ]
        messages.append({"role": "user", "content": message})
        result = agent.invoke({"messages": messages})
        return result["messages"][-1].text
    except Exception as e:
        return f"Error querying database: {str(e)}"

demo = gr.ChatInterface(
    fn=ask_chatbot,
    title="Employee Information Chatbot (Multi-DB)",
    description="Ask questions across employee profiles (dojo_users.db) and HR/payroll records (hr_records.db).",
    examples=[
        "Show the name, department, designation, and base salary of all employees in Unit-1.",
        "Which employees have overdue or pending safety training, and what shift are they in?",
        "Compare average base salary and performance rating by department.",
    ],
)

if __name__ == "__main__":
    demo.launch()
