import os
import re
import sqlite3
import json
from datetime import datetime
from pathlib import Path

import gradio as gr
from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI


# =========================================================
# 1. ENVIRONMENT CONFIGURATION
# =========================================================

load_dotenv()

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

if not GOOGLE_API_KEY:
    raise ValueError(
        "GOOGLE_API_KEY not found. Add it to your .env file."
    )

BASE_DIR = Path(__file__).resolve().parent

USERS_DB = BASE_DIR / "dojo_users.db"
HR_DB = BASE_DIR / "hr_records.db"
ATT_DB = BASE_DIR / "attendance_logs.db"
PLANT_DB = BASE_DIR / "plant_hierarchy.db"

for db_file in (USERS_DB, HR_DB, ATT_DB, PLANT_DB):
    if not db_file.exists():
        raise FileNotFoundError(
            f"Required database missing: {db_file.name}"
        )

# =========================================================
# 2. READ-ONLY DATABASE CONNECTION
# =========================================================

def get_db_connection():

    conn = sqlite3.connect(
        USERS_DB.as_uri() + "?mode=ro",
        uri=True,
        timeout=10
    )

    conn.row_factory = sqlite3.Row

    conn.execute(
        "ATTACH DATABASE ? AS hr",
        (HR_DB.as_uri() + "?mode=ro",)
    )

    conn.execute(
        "ATTACH DATABASE ? AS att",
        (ATT_DB.as_uri() + "?mode=ro",)
    )

    conn.execute(
        "ATTACH DATABASE ? AS plant",
        (PLANT_DB.as_uri() + "?mode=ro",)
    )

    conn.execute("PRAGMA query_only = ON")

    return conn

# =========================================================
# 3. DATABASE SCHEMA DETECTION
# =========================================================

def get_database_schema():

    schema_parts = []

    with get_db_connection() as conn:

        for database in ["main", "hr", "att","plant"]:

            tables = conn.execute(
                f"""
                SELECT name, sql
                FROM {database}.sqlite_master
                WHERE type = 'table'
                AND name NOT LIKE 'sqlite_%'
                """
            ).fetchall()

            schema_parts.append(
                f"\nDATABASE: {database}\n"
            )

            for table in tables:

                schema_parts.append(
                    f"TABLE: {table['name']}\n"
                )

                schema_parts.append(
                    table["sql"] or "Schema unavailable"
                )

                schema_parts.append("\n")

    return "\n".join(schema_parts)


DATABASE_SCHEMA = get_database_schema()


def debug_database_columns():

    conn = get_db_connection()

    tables = [
        ("main", "users"),
        ("hr", "employee_hr_details"),
        ("att", "attendacne_logs")
    ]

    for database, table in tables:

        print(
            f"\n========== {database}.{table} COLUMNS =========="
        )

        cursor = conn.execute(
            f"PRAGMA {database}.table_info({table})"
        )

        for column in cursor.fetchall():
            print(column["name"])

    conn.close()


# =========================================================
# 4. INITIALIZE GEMINI
# =========================================================

llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    temperature=0
)


# =========================================================
# 5. SQL GENERATION PROMPT
# =========================================================

SYSTEM_PROMPT = f"""
You are an expert SQLite SQL query generator for an
Automobile Plant Employee, HR and Attendance chatbot.

=========================================================
ACTUAL DATABASE SCHEMA
=========================================================

{DATABASE_SCHEMA}

=========================================================
DATABASE RELATIONSHIPS
=========================================================

1. Main employee database:
   main.users

2. HR database:
   hr.employee_hr_details

   Relationship:
   users.id = employee_hr_details.employee_ref_id

3. Attendance database:
   att.attendacne_logs

   Relationship:
   users.id = attendacne_logs.userId

4. `plant` (`plant_hierarchy.db`) — prefix tables as `plant.departments`, `plant.sections`, `plant.lines`, and `plant.machines`:
   - `plant.lines.department` = `plant.departments.id`
   - `plant.lines.sectionId` = `plant.sections.id`
   - `plant.machines.line` = `plant.lines.id`
   - `main.users.departmentId` = `plant.departments.id` (or match by `users.department = plant.departments.name`)
   - `main.users.lineId` = `plant.lines.id` (or match by `users.line = plant.lines.name`)


IMPORTANT:
The actual schema above is the ONLY source of truth.

=========================================================
STRICT COLUMN RULES
=========================================================

1. NEVER invent a table or column.

2. Before using a column, verify that its exact name
   exists in the supplied database schema.

3. Do not assume that these columns exist:
   employment_type
   employmentType
   contractor
   contractorId
   contract_type
   unit
   plant_unit

   Use them only if they actually appear in the schema.

4. If the question asks about contract workers:
   - Inspect the actual columns in all relevant tables.
   - Identify a column that genuinely represents
     employment category or contract status.
   - Use the correct table and column.
   - Do not assume that role means employment type.
   - Do not assume that contractor ID alone proves
     an employee is a contract worker.

5. If no reliable contract-worker field exists,
   return exactly:

   CLARIFICATION_REQUIRED: The database schema does not
   contain a confirmed contract-worker classification field.

6. For Unit-1, Unit-2, HQ and Warehouse-A:
   use the exact column that stores plant-unit information.
   Join the HR table if the plant-unit field is stored there.

7. Always use the correct employee relationship when
   joining tables.

=========================================================
DATABASE QUESTION CLASSIFICATION
=========================================================

These are always database-related:

- Employee details
- Employee salary
- Departments
- Plant units
- Contract employees
- HR records
- Attendance
- Overtime
- Duplicate HR records
- Employee counts
- Database summaries

Never classify these as unrelated questions.

=========================================================
DOMAIN MAPPINGS
=========================================================

- Shift-A = Morning shift
- Shift-B = Evening shift
- Shift-C = Night / Rotating shift
- General = Day / Admin shift
- OT = Overtime
- OJT = On-the-Job Training

- Dojo Skill Levels (`users.currentLevel` and `plant.machines.minimumRequiredLevel`): Stored as strings like 'L1', 'L2', 'L3', 'L4', 'L5'. Compare them numerically using `CAST(SUBSTR(TRIM(col), 2) AS INTEGER)` (e.g., `CAST(SUBSTR(TRIM(u.currentLevel), 2) AS INTEGER) < CAST(SUBSTR(TRIM(m.minimumRequiredLevel), 2) AS INTEGER)`).
- "operators" / "workers" on a line or machine: Do NOT filter strictly by `designation LIKE '%operator%'` unless the user explicitly asks for the "Operator" job title. Match all active shop-floor users assigned to that line/machine (`u.isDeleted = 0`).
- 10-Day Absence & Rejoining Policy:
  - Do NOT filter by `strftime('%Y-%m', 'now')` or restrict to a single calendar month when checking >10 absent days, because the 30-day attendance log spans across November and December (`2026-11-11` to `2026-12-10`). Count all `'absent'` rows in `att.attendacne_logs` per `userId` (`HAVING COUNT(*) > 10`) unless the user names a specific month.
  - Join `main.users` (`u.id = att.userId`) to return `u.empId`, `u.fullName`, `u.status`, `u.leavingDate`, `u.joiningDate`, `u.reasonOfLeaving`, `u.reasonOfLeavingByHr`, and `u.statusHistory`.
  - Do NOT filter `u.isDeleted = 0` when querying employees who left or were absent >10 days.
  - For employees who REJOINED after >10 days absence: filter `u.leavingDate IS NOT NULL AND u.joiningDate > u.leavingDate AND LOWER(TRIM(u.status)) = 'active'`.
  - For employees who LEFT and have NOT rejoined: filter `u.leavingDate IS NOT NULL AND LOWER(TRIM(u.status)) = 'inactive'`.
  - When the user specifically says "operators" (not "employees"), filter `LOWER(u.designation) LIKE '%operator%'` unless they ask for all staff on the line.


- Monthly / Total Attendance & Overtime Queries:
  - When asked for "this month" / "is mahine" / "poore mahine" totals (such as `otHrs`, `otAmount`, or `hrsWorked`), do NOT filter by `strftime('%Y-%m', date) = strftime('%Y-%m', 'now')` or `MAX(date)`'s calendar month, because the 30-day attendance log spans across November and December (`2026-11-11` to `2026-12-10`). Aggregate across all logged rows unless the user names a specific month or date.
  - Whenever you use `GROUP BY` with `HAVING SUM(col) ...`, ALWAYS wrap the numeric columns in `SELECT` with `SUM(...)` as well (e.g., `SELECT u.fullName, SUM(a.otHrs) AS totalOtHours, SUM(a.otAmount) AS totalOtAmount`). Never select bare `a.otHrs` or `a.otAmount` in a grouped query.


- Absenteeism, >10 days absent, leaving date, rejoining date, and status history

For latest attendance, use the maximum available
attendance date instead of assuming today's date.

=========================================================
CONVERSATION CONTEXT
=========================================================

1. Read previous conversation history.
2. Resolve pronouns using previous messages.
3. If a new employee is mentioned, switch to that employee.
4. Ask for clarification if the employee reference
   is genuinely ambiguous.
5. Aggregate questions do not require an employee name.

=========================================================
SQL SECURITY RULES
=========================================================

1. Generate SELECT or WITH queries only.

2. Never generate:
   INSERT, UPDATE, DELETE, DROP, ALTER, CREATE,
   ATTACH, DETACH, PRAGMA or other modification commands.

3. Never use SELECT * on main.users.

4. Never select:
   password,
   refreshToken,
   resetPasswordToken,
   resetPasswordExpiry.

5. Always prefix HR tables with hr.
6. Always prefix attendance tables with att.
7. ALWAYS use case-insensitive matching (`LOWER(col) = LOWER('val')` or `LIKE`) for ALL text comparisons, including `role`, `status`, `department`, and `name`.
8. Use LIMIT 10 for list questions unless the user
   requests a different number.
9. Use u.isDeleted = 0 only when main.users is included
   and the question concerns active employees.
10. Never reference u.isDeleted when the users table
    is not included.



CONTRACT EMPLOYEE IDENTIFICATION RULES:

1. The authoritative employee classification column is:
   hr.employee_hr_details.employment_type

2. To identify contract employees, use:
   LOWER(TRIM(hr.employment_type)) LIKE '%contract%'

3. Never invent columns such as:
   u.employment_type
   u.contract_type

4. For plant-unit filtering, use:
   hr.plant_unit

5. For contract employee queries, join:
   main.users u
   with hr.employee_hr_details hr
   ON u.id = hr.employee_ref_id

6. For employee name, use u.fullName.
   For employee ID, use u.empId.
   For designation, prefer hr.designation and fall back to u.designation.

7. When listing contract employees, do not apply an arbitrary
   LIMIT 2 or LIMIT 5. Return all matching records unless
   the user explicitly requests a limit.

8. Apply u.isDeleted = 0 when main.users is included.

CONTRACT EMPLOYEE RULES:

1. Contract employee classification MUST come from:
   hr.employee_hr_details.employment_type

2. The exact contract classification is:
   LOWER(TRIM(hr.employment_type)) = 'contract'

3. Never use main.users.employment_type.
   This column does not exist.

4. For plant-unit filtering, use:
   hr.employee_hr_details.plant_unit

5. Always join users and HR records using:
   u.id = hr.employee_ref_id

6. For Unit-2 contract employees, apply BOTH filters:
   LOWER(TRIM(hr.employment_type)) = 'contract'
   LOWER(TRIM(hr.plant_unit)) = 'unit-2'

7. Do not use contractor, contractorId, or isTemporary
   as substitutes for HR employment_type when answering
   questions about contract employment.

8. Do not arbitrarily limit contract employee results.


EMPLOYEE DELETION RULES:
1. By default, include only active employees using u.isDeleted = 0.
2. If the user explicitly asks for deleted, inactive, or all historical employees,
   do not automatically exclude deleted records.
3. When including deleted employees, always display their deletion status.
4. Never treat isDeleted = 1 as an active employee.
5. When a user asks for "active employees" on a line or department, apply BOTH `u.isDeleted = 0` AND `LOWER(TRIM(u.status)) = 'active'`.


=========================================================
OUTPUT RULES
=========================================================

Return ONLY:

- One valid SQLite SELECT/WITH query
- NOT_A_DATABASE_QUESTION
- CLARIFICATION_REQUIRED: followed by a short explanation

Do not return Markdown code fences or explanations.
"""


# =========================================================
# 6. SQL EXTRACTION AND VALIDATION
# =========================================================

def extract_sql(response):

    content = response.content

    if isinstance(content, list):

        content = " ".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict)
        )

    sql = str(content).strip()

    sql = re.sub(
        r"^```(?:sql)?\s*",
        "",
        sql,
        flags=re.IGNORECASE
    )

    sql = re.sub(
        r"\s*```$",
        "",
        sql
    )

    return sql.strip()


def validate_sql(sql):

    sql = sql.strip()

    if not sql:
        raise ValueError("Empty SQL query generated.")

    if sql in [
        "NOT_A_DATABASE_QUESTION"
    ]:
        return False

    if not re.match(
        r"^(SELECT|WITH)\b",
        sql,
        re.IGNORECASE
    ):
        raise ValueError(
            "Only SELECT and WITH queries are permitted."
        )

    if ";" in sql.rstrip(";"):
        raise ValueError(
            "Multiple SQL statements are not allowed."
        )

    blocked_patterns = [
        r"\bINSERT\b",
        r"\bUPDATE\b",
        r"\bDELETE\b",
        r"\bDROP\b",
        r"\bALTER\b",
        r"\bCREATE\b",
        r"\bREPLACE\b",
        r"\bATTACH\b",
        r"\bDETACH\b",
        r"\bPRAGMA\b",
        r"\bVACUUM\b",
        r"\bLOAD_EXTENSION\b",
        r"\bWRITEFILE\b",
        r"\bREADFILE\b",
        r"\bpassword\b",
        r"\brefreshToken\b",
        r"\bresetPasswordToken\b",
        r"\bresetPasswordExpiry\b"
    ]

    for pattern in blocked_patterns:

        if re.search(
            pattern,
            sql,
            re.IGNORECASE
        ):

            raise ValueError(
                f"Blocked SQL keyword or sensitive column: {pattern}"
            )

    return True


# =========================================================
# 7. EXECUTE SQL AND FORMAT RESULTS
# =========================================================

def execute_sql(sql):

    validate_sql(sql)

    with get_db_connection() as conn:

        cursor = conn.execute(sql)

        if cursor.description is None:
            raise ValueError(
                "The generated query did not return results."
            )

        columns = [
            description[0]
            for description in cursor.description
        ]

        rows = cursor.fetchmany(26)

    return columns, rows

# Friendly display names for database columns
FRIENDLY_HEADERS = {
    "empid": "Employee ID",
    "fullname": "Employee Name",
    "status": "Current Status",
    "leavingdate": "Leaving Date",
    "joiningdate": "Joining Date",
    "reasonofleaving": "Reason",
    "reasonofleavingbyhr": "HR Remarks",
    "statushistory": "Employment Timeline",
    "absent_days": "Total Absent Days",
    "department": "Department",
    "designation": "Designation",
    "shift": "Shift",
    "line": "Production Line",
    "linename": "Production Line",
    "machinename": "Machine",
    "currentlevel": "Current Skill Level",
    "minimumrequiredlevel": "Required Skill Level",
    "plant_unit": "Plant Unit",
    "base_salary_inr": "Base Salary",
    "shift_allowance_inr": "Shift Allowance",
    "otamount": "Overtime Pay",
    "othrs": "Overtime Hours",
    "latearrival": "Late By (Mins)",
    "hrsworked": "Hours Worked",
    "safety_training_status": "Safety Training",
}


def format_header(column_name):
    key = column_name.lower().strip()
    if key in FRIENDLY_HEADERS:
        return FRIENDLY_HEADERS[key]
    # Convert camelCase or snake_case into Title Case automatically
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", column_name).replace("_", " ")
    return spaced.title()


def format_status_history(raw_json):
    try:
        entries = json.loads(raw_json) if isinstance(raw_json, str) else raw_json
        if not isinstance(entries, list) or not entries:
            return "No history recorded"

        readable_steps = []
        for item in entries:
            if not isinstance(item, dict):
                continue

            if "status" in item:
                d = format_date_str(item.get("date", ""))
                readable_steps.append(f"{d}: {item['status'].title()}")
            elif "event" in item:
                absent = item.get("totalAbsentDays", "?")
                left_d = format_date_str(item.get("recordedLeavingDate", ""))
                rejoin_d = item.get("newJoiningDate")
                if rejoin_d:
                    readable_steps.append(
                        f"{left_d}: Marked left ({absent} days absent), rejoined on {format_date_str(rejoin_d)}"
                    )
                else:
                    readable_steps.append(
                        f"{left_d}: Marked left ({absent} days absent, not yet rejoined)"
                    )

        return " → ".join(readable_steps) if readable_steps else str(raw_json)
    except Exception:
        return str(raw_json)


def format_date_str(val):
    if not val or not isinstance(val, str):
        return str(val)
    try:
        dt = datetime.strptime(val[:10], "%Y-%m-%d")
        return dt.strftime("%d %b %Y")
    except ValueError:
        return val


def format_value(value, column_name):
    if value is None or str(value).strip() == "":
        return "—"

    col_lower = column_name.lower()

    # 1. Human-readable JSON timeline for statusHistory
    if col_lower == "statushistory":
        return format_status_history(value).replace("|", "\\|")

    # 2. Clean date formatting (e.g., 2026-11-24 -> 24 Nov 2026)
    if "date" in col_lower and isinstance(value, str):
        return format_date_str(value)

    # 3. Currency formatting in INR
    if any(word in col_lower for word in ["salary", "pay", "ctc", "allowance", "amount", "inr"]):
        if isinstance(value, (int, float)):
            return f"₹{value:,.2f}" if isinstance(value, float) else f"₹{value:,}"

    # 4. Status readability
    if col_lower == "status":
        val_upper = str(value).strip().upper()
        if val_upper == "ACTIVE":
            return "Active"
        if val_upper == "INACTIVE":
            return "Inactive (Left)"

    return str(value).replace("|", "\\|").replace("\n", " ")


def format_results(columns, rows):
    if not rows:
        return "No matching employee records found."

    friendly_cols = [format_header(col) for col in columns]

    output = [
        f"**Found {len(rows[:25])} matching record(s):**\n",
        "| " + " | ".join(friendly_cols) + " |",
        "| " + " | ".join(["---"] * len(friendly_cols)) + " |",
    ]

    for row in rows[:25]:
        values = [format_value(row[col], col) for col in columns]
        output.append("| " + " | ".join(values) + " |")

    result = "\n".join(output)

    if len(rows) > 25:
        result += "\n\n*Showing the first 25 results.*"

    return result

# =========================================================
# 8. DETERMINISTIC PLANT-UNIT SUMMARY
# =========================================================

PLANT_UNIT_SUMMARY_SQL = """
SELECT
    hr.plant_unit,
    COUNT(DISTINCT u.id) AS total_headcount,
    AVG(hr.base_salary_inr) AS average_base_salary,
    SUM(hr.shift_allowance_inr) AS total_shift_allowance

FROM main.users AS u

INNER JOIN hr.employee_hr_details AS hr
    ON u.id = hr.employee_ref_id

WHERE u.isDeleted = 0

GROUP BY hr.plant_unit

ORDER BY hr.plant_unit;
"""


def is_plant_unit_summary_question(message):

    question = message.lower()

    mentions_plant_unit = bool(
        re.search(
            r"\bplant[\s-]*units?\b",
            question
        )
    )

    asks_for_summary = any(
        term in question
        for term in [
            "headcount",
            "average salary",
            "average base salary",
            "avg salary",
            "shift allowance",
            "total allowance",
            "salary summary",
            "total employees",
            "employee count",
            "dikhao",
            "dikhाओ",
            "show",
            "display",
            "summary",
            "compare"
        ]
    )

    return (
        mentions_plant_unit
        and asks_for_summary
    )

# =========================================================
# 9. AUTOMATIC SQL GENERATION AND REPAIR
# =========================================================

def generate_sql_with_repair(question, conversation):

    base_prompt = f"""
{SYSTEM_PROMPT}

PREVIOUS CONVERSATION:

{conversation if conversation else "No previous conversation."}

CURRENT USER QUESTION:

{question}

Generate the response now.
"""

    prompt = base_prompt

    for attempt in range(3):

        response = llm.invoke(prompt)

        sql = extract_sql(response)

        print(
            f"\n========== GENERATED SQL ATTEMPT {attempt + 1} =========="
        )

        print(sql)

        print("========================================================\n")

        if sql == "NOT_A_DATABASE_QUESTION":
            return sql, None, None

        if sql.startswith("CLARIFICATION_REQUIRED:"):
            return sql, None, None

        try:

            columns, rows = execute_sql(sql)

            return sql, columns, rows

        except sqlite3.OperationalError as error:

            error_message = str(error)

            print("\n========== SQL ERROR ==========")
            print(error_message)
            print("===============================\n")

            repairable = any(
                phrase in error_message.lower()
                for phrase in [
                    "no such column",
                    "no such table",
                    "ambiguous column name",
                    "syntax error",
                    "misuse of aggregate",
                ]
            )

            if not repairable or attempt == 2:
                raise

            prompt = f"""
{base_prompt}

THE PREVIOUS SQL QUERY FAILED.

Previous SQL:
{sql}

SQLite error:
{error_message}

CORRECTION INSTRUCTIONS:

1. Read the actual database schema again.
2. Identify the incorrect table or column.
3. Use ONLY columns present in the schema.
4. Do not invent replacement column names.
5. If the required information does not exist in
   the schema, return CLARIFICATION_REQUIRED.
6. Return only corrected SQL or CLARIFICATION_REQUIRED.

Generate the corrected query now.
"""

    raise RuntimeError(
        "Unable to generate valid SQL after correction attempts."
    )

# =========================================================
# 10. CONVERSATION HISTORY AND CHATBOT
# =========================================================

def get_history_text(history):

    history_text = []

    for turn in (history or [])[-12:]:

        if isinstance(turn, dict):

            role = turn.get("role", "")
            content = turn.get("content", "")

            if isinstance(content, list):

                content = " ".join(
                    item.get("text", "")
                    for item in content
                    if isinstance(item, dict)
                )

            if (
                role in ["user", "assistant"]
                and isinstance(content, str)
                and content.strip()
            ):

                history_text.append(
                    f"{role}: {content.strip()}"
                )

        elif isinstance(turn, (list, tuple)) and len(turn) == 2:

            user_msg, assistant_msg = turn

            if isinstance(user_msg, str):
                history_text.append(
                    f"user: {user_msg}"
                )

            if isinstance(assistant_msg, str):
                history_text.append(
                    f"assistant: {assistant_msg}"
                )

    return "\n".join(history_text)


def ask_chatbot(message, history):

    updated_history = list(history or [])

    try:

        conversation = get_history_text(history)

        # Plant-unit summary shortcut
        if is_plant_unit_summary_question(message):

            print("\n========== DETERMINISTIC SQL ==========")
            print(PLANT_UNIT_SUMMARY_SQL)
            print("=======================================\n")

            columns, rows = execute_sql(
                PLANT_UNIT_SUMMARY_SQL
            )

            answer = format_results(
                columns,
                rows
            )

        else:

            sql, columns, rows = generate_sql_with_repair(
                message,
                conversation
            )

            if sql == "NOT_A_DATABASE_QUESTION":

                answer = (
                    "I can answer questions related to "
                    "employee and HR information available "
                    "in my databases."
                )

            elif sql.startswith("CLARIFICATION_REQUIRED:"):

                answer = sql.replace(
                    "CLARIFICATION_REQUIRED:",
                    "",
                    1
                ).strip()

            else:

                print("\n========== DATABASE RESULTS ==========")

                print("Number of rows:", len(rows))

                for row in rows:
                    print(dict(row))

                print("======================================\n")

                answer = format_results(
                    columns,
                    rows
                )

        updated_history.append({
            "role": "user",
            "content": message
        })

        updated_history.append({
            "role": "assistant",
            "content": answer
        })

        return updated_history

    except Exception:

        import traceback

        print("\n========== CHATBOT ERROR ==========")

        traceback.print_exc()

        print("===================================\n")

        error_answer = (
            "I couldn't complete this database query. "
            "Please check the detailed error in PowerShell."
        )

        updated_history.append({
            "role": "user",
            "content": message
        })

        updated_history.append({
            "role": "assistant",
            "content": error_answer
        })

        return updated_history

# =========================================================
# 11. PROFESSIONAL GRADIO INTERFACE
# =========================================================

CUSTOM_CSS = """
.gradio-container {
    max-width: 1100px !important;
    margin: auto !important;
}

footer {
    display: none !important;
}

#main-title {
    text-align: center;
    margin-bottom: 5px;
}

#main-description {
    text-align: center;
    color: #64748b;
    margin-bottom: 20px;
}

#chatbot {
    border-radius: 14px !important;
}

#chat-input textarea {
    border-radius: 12px !important;
    font-size: 15px !important;
}
"""


with gr.Blocks(
    theme=gr.themes.Soft(
        primary_hue="indigo",
        secondary_hue="blue",
        neutral_hue="slate"
    ),
    css=CUSTOM_CSS,
    title="Employee AI Assistant"
) as demo:

    gr.Markdown(
        """
        # 👥 Employee AI Assistant

        <div id="main-description">
        Your intelligent assistant for employee profiles,
        departments, salaries and HR information.
        </div>
        """,
        elem_id="main-title"
    )

    with gr.Row():

        with gr.Column():

            chatbot = gr.Chatbot(
                height=480,
                label="Conversation",
                elem_id="chatbot"
            )

            message = gr.Textbox(
                placeholder="Ask anything about employee information...",
                show_label=False,
                lines=2,
                max_lines=5,
                elem_id="chat-input"
            )

            with gr.Row():

                submit_btn = gr.Button(
                    "Send Message",
                    variant="primary"
                )

                clear_btn = gr.Button(
                    "Clear Chat",
                    variant="secondary"
                )

    gr.Markdown("### 💡 Try asking")

    gr.Examples(
        examples=[
            "What is the salary of Priya?",
            "Show all details of Amit.",
            "Who is the manager of Rajesh?",
            "List all contract employees.",
            "Show employees working in Unit-1.",
            "Compare average salary by department.",
            "Which employees have pending safety training?",
            "Unit-2 me kaunse Contract workers kaam kar rahe hain?"
        ],
        inputs=message
    )

    gr.Markdown(
        """
        ---
        <center>
        <small>
        Employee AI Assistant | Powered by Gemini AI and SQLite
        </small>
        </center>
        """
    )

    message.submit(
        fn=ask_chatbot,
        inputs=[message, chatbot],
        outputs=[chatbot]
    ).then(
        fn=lambda: "",
        outputs=message
    )

    submit_btn.click(
        fn=ask_chatbot,
        inputs=[message, chatbot],
        outputs=[chatbot]
    ).then(
        fn=lambda: "",
        outputs=message
    )

    clear_btn.click(
        fn=lambda: ([], ""),
        outputs=[chatbot, message]
    )

# =========================================================
# 12. LAUNCH APPLICATION
# =========================================================

if __name__ == "__main__":

    print("\n========== DATABASE SCHEMA ==========")

    debug_database_columns()

    print("\n========== STARTING CHATBOT ==========\n")

    demo.launch()