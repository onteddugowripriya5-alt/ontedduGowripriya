# SportSphere — Cloud-Based Sports Event Management & Ticketing Platform

SportSphere is a beginner-friendly Flask web application hosted on **Amazon EC2** and integrated with **Amazon DynamoDB**, **Amazon SNS**, and **AWS IAM**.

## Features
- **Public Event Catalog (`/`)**: Browse upcoming sports events, filter by sport, and view real-time ticket availability.
- **Authentication & Roles (`/register`, `/login`, `/logout`)**: Password hashing (`werkzeug.security`), Flask sessions, CSRF protection, and role-based access (`attendee`, `organizer`, `admin`).
- **Role-Aware Dashboard (`/dashboard`)**:
  - **Attendee**: Book tickets (up to 10 per order) with atomic DynamoDB inventory updates and cancel personal bookings.
  - **Organizer**: Create sports events, publish SNS event alerts, and update/delete owned events.
  - **Admin**: Seed 4 synthetic sample events, manage user roles/status, inspect DynamoDB query latency, and trigger SNS test alerts.
- **Health Endpoint (`/health`)**: Returns JSON health status and live DynamoDB ping latency in milliseconds.

## Repository Structure
```text
SportSphere/
├── templates/
│   ├── index.html
│   ├── login.html
│   ├── register.html
│   └── dashboard.html
├── app.py
├── requirements.txt
├── README.md
└── .gitignore
```

## AWS Resources Required (`us-east-1`)
1. **Amazon DynamoDB Tables** (On-Demand capacity):
   - `SportSphere_Users` — Partition key: `email` (String)
   - `SportSphere_Events` — Partition key: `event_id` (String)
   - `SportSphere_Bookings` — Partition key: `booking_id` (String)
2. **Amazon SNS Standard Topic**:
   - `SportSphere-Alerts` with a confirmed email subscription (your own test email).
   - *Note*: SNS broadcasts to all confirmed subscribers on the shared topic. SportSphere intentionally excludes private emails and PII from SNS payloads.
3. **AWS IAM Role for EC2**:
   - Instance profile attached to the EC2 instance granting least-privilege DynamoDB access on the three `SportSphere_*` tables and `sns:Publish` on `SportSphere-Alerts`.

## Environment Variables
```bash
export AWS_REGION="us-east-1"
export USERS_TABLE="SportSphere_Users"
export EVENTS_TABLE="SportSphere_Events"
export BOOKINGS_TABLE="SportSphere_Bookings"
export SNS_TOPIC_ARN="arn:aws:sns:us-east-1:<YOUR_ACCOUNT_ID>:SportSphere-Alerts"
export FLASK_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export ADMIN_SETUP_CODE="sport-admin-2026"
```

## Setup & Run on EC2 (Ubuntu)
```bash
git clone <YOUR_GITHUB_REPO_URL>
cd <YOUR_REPO_FOLDER>
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
gunicorn --bind 0.0.0.0:8000 app:app
```

Open `http://<EC2_PUBLIC_IP>:8000` in your browser. Press `Ctrl+C` in the terminal to stop Gunicorn.
*(Note: Student labs use synthetic sample data over HTTP. Production deployments require HTTPS via an Application Load Balancer or reverse proxy with TLS certificates.)*
