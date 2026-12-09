# Employee Information Chatbot

An AI-powered Employee Information Chatbot that allows users to retrieve employee information using natural-language questions. The application uses Google Gemini, LangChain, Gradio, and SQLite to convert user questions into SQL queries and return relevant employee information.

## Features

- **Natural Language Queries:** Ask questions about employee records in everyday language.
- **AI-Powered Responses:** Uses Google Gemini to understand user questions.
- **SQL Database Integration:** Retrieves information from SQLite databases.
- **Multi-Database Support:** Connects employee and HR information stored in separate databases.
- **Employee Information Retrieval:** Supports questions about employee details, departments, designations, managers, skills, and other available HR fields.
- **Interactive Chat Interface:** Provides a user-friendly interface using Gradio.
- **Read-Only Database Access:** Designed to retrieve information without modifying database records.

## Tech Stack

- Python
- Google Gemini API
- LangChain
- Gradio
- SQLite
- SQLAlchemy
- Python Dotenv

## Project Structure

```text
Employee-Information-Chatbot/
│
├── app1.py
├── requirements.txt
├── .gitignore
├── README.md
│
├── dojo_users.db       # Local database (not uploaded)
├── hr_records.db       # Local database (not uploaded)
│
└── .env                # API key configuration (not uploaded)
```

## Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/AnshAggarwal0104/Employee-Information-Chatbot.git
cd Employee-Information-Chatbot
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

Activate it on Windows:

```bash
venv\Scripts\activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure the Google Gemini API Key

Create a `.env` file in the project directory:

```env
GOOGLE_API_KEY=your_google_gemini_api_key
```

Replace the placeholder with your own API key.

### 5. Add the Required Databases

Place these database files in the project root directory:

- `dojo_users.db`
- `hr_records.db`

The application requires the expected database tables and schema to be present.

**Note:** Database files are not included in this public repository because they may contain private employee information.

### 6. Run the Application

```bash
python app1.py
```

Open the local Gradio URL displayed in your terminal.

## Example Questions

You can ask questions such as:

- What is the salary of Priya?
- What is the department of Amit?
- Who is the manager of Rajesh?
- What are the skills of an employee?
- Show the details of a particular employee.
- Find employees working in a particular department.
- Which active employees have overdue or pending safety training, and what are their shift, reporting manager, and work location?
- List all contract employees along with their department, base salary, bonus eligibility, and performance rating.
- Rank all reporting managers by the average performance rating and average attendance percentage of their team members.
- Find employees whose overtime hours are above the company average, and show their department, shift, and remaining leaves.

The chatbot answers based on the information available in the connected databases.

## Security

- Keep your Google Gemini API key inside `.env`.
- Do not upload `.env` to GitHub.
- Do not upload real employee databases or confidential employee information.
- Use only authorized database access.
- The application is intended for read-only information retrieval.

## Future Improvements

- Improve response speed and SQL query generation.
- Add employee filtering and advanced search.
- Improve error handling and query validation.
- Add authentication and role-based access.
- Enhance the chat interface.
- Add support for more database sources.

## Author

**Ansh Aggarwal**

GitHub: [AnshAggarwal0104](https://github.com/AnshAggarwal0104)

## License

This project is available for educational and portfolio purposes. Add a formal license if you want to specify reuse and distribution permissions.