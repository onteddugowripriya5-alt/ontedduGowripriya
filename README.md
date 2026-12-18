# ontedduGowripriya
SportSphere
Cloud-Based Sports Event Management and Ticketing Platform
Beginner AWS Student Implementation Guide (6 Milestones)
Python + Flask 
Amazon EC2 
Amazon DynamoDB 
Amazon SNS 
Project Overview & Architecture
AWS IAM
SportSphere is a simple cloud-hosted Flask web application where attendees browse sports events and
book tickets, organizers publish and manage events, and administrators oversee users, sample data,
DynamoDB query latency, and SNS alerts.
Amazon EC2 (Ubuntu)
Student Browser
HTTP :8000
Gunicorn + Flask (app.py)
Boto3 SDK (No hard-coded keys)
Amazon DynamoDB
SportSphere_Users
SportSphere_Events / Bookings
IAM Role: SportSphere-EC2-Role
Amazon SNS
Topic: SportSphere-Alerts
Confirmed Test Email Subscriber
Defaults & Cost Notes
Default Region: 
us-east-1 (N. Virginia). Keep all resources in this same region.
Low-Cost Configuration: EC2 
t2.micro or 
t3.micro (AWS Free Tier eligible for new accounts; otherwise
~$0.01/hr while running), DynamoDB On-Demand capacity (pay only per read/write), and SNS email
notifications (first 1,000 emails/month free).
Security & Privacy Note: Lab testing runs over HTTP using synthetic sample data only (real
deployments require HTTPS). Admin account registration is protected by an environment variable
ADMIN_SETUP_CODE .
Milestone 1: Create AWS Resources
us-east-1 .
Objective: Provision the three DynamoDB tables, the Amazon SNS alert topic, and the least-privilege EC2
IAM role in 
Step 1A: Create Three Amazon DynamoDB Tables
DynamoDB stores users, sports events, and ticket bookings with zero database server administration.
1. Open the AWS Management Console, verify the top-right region is US East (N. Virginia) us-east-1, and
open DynamoDB.
2. Click Create table and create each of the three tables below using Default settings (or Customize
settings → On-demand capacity mode so you pay nothing when idle):
Table Name
Partition Key
(Type)
Sort
Key
Key Attributes Stored by 
app.py
SportSphere_Users
email (String)
SportSphere_Events
event_id
(String)
SportSphere_Bookings
None
email , 
full_name , 
created_at
None
password_hash , 
event_id , 
title , 
sport , 
role , 
is_active ,
venue , 
event_date ,
ticket_price , 
total_tickets , 
status , 
available_tickets ,
organizer_email , 
created_at
booking_id
(String)
None
booking_id , 
event_id , 
event_title , 
attendee_name , 
user_email ,
quantity , 
total_amount , 
created_at
Step 1B: Create the Amazon SNS Topic & Confirm Email Subscription
status ,
SNS sends real-time notifications when events are published or bookings are confirmed/cancelled.
1. In the AWS Console, open Simple Notification Service (SNS) in 
us-east-1 .
2. Click Topics → Create topic. Select Standard, enter Name 
SportSphere-Alerts , and click Create topic.
3. Copy the ARN (example: 
arn:aws:sns:us-east-1:123456789012:SportSphere-Alerts ) for Milestone 4.
4. Click Create subscription, set Protocol to Email, enter your own test email address, and click Create
subscription.
5. Open your email inbox and click Confirm subscription in the AWS notification email.
Shared-Topic Delivery Warning: Amazon SNS broadcasts messages to every confirmed subscriber on
SportSphere-Alerts . Use only a confirmed test email you control. SportSphere intentionally excludes attendee
emails and private data from SNS notification payloads.
Step 1C: Create the Least-Privilege EC2 IAM Role
An IAM Role lets your Flask app call DynamoDB and SNS securely without storing AWS Access Keys on disk
or GitHub.
1. Open IAM → Policies → Create policy → JSON. Replace the editor text with the policy below (swap
<YOUR_ACCOUNT_ID> with your 12-digit AWS Account ID):
{
}
"Version": "2012-10-17",
"Statement": [
{
"Sid": "SportSphereDynamoDBAccess",
"Effect": "Allow",
"Action": [
"dynamodb:GetItem",
"dynamodb:PutItem",
"dynamodb:UpdateItem",
"dynamodb:DeleteItem",
"dynamodb:Scan"
],
"Resource": [
"arn:aws:dynamodb:us-east-1:<YOUR_ACCOUNT_ID>:table/SportSphere_Users",
"arn:aws:dynamodb:us-east-1:<YOUR_ACCOUNT_ID>:table/SportSphere_Events",
"arn:aws:dynamodb:us-east-1:<YOUR_ACCOUNT_ID>:table/SportSphere_Bookings"
]
},
{
"Sid": "SportSphereSNSPublish",
"Effect": "Allow",
"Action": "sns:Publish",
"Resource": "arn:aws:sns:us-east-1:<YOUR_ACCOUNT_ID>:SportSphere-Alerts"
}
]
2. Click Next, name the policy 
SportSphere-App-Policy , and click Create policy.
3. Go to IAM → Roles → Create role. Choose AWS service, Use case EC2, and click Next.
4. Search and select 
SportSphere-App-Policy , click Next, name the role 
SportSphere-EC2-Role , and click
Create role.
SportSphere-EC2-Role ).
Expected Result: Three Active DynamoDB tables, one SNS topic with a Confirmed email subscription, and
one IAM Role (
Verification Checklist:
All 3 DynamoDB tables show status Active in 
us-east-1 .
SNS subscription status shows Confirmed (not PendingConfirmation).
SportSphere-EC2-Role has 
SportSphere-App-Policy attached.
Milestone 2: Upload Code to GitHub
Objective: Extract 
SportSphere_Source.zip and upload the project files so 
the GitHub repository root.
app.py and 
1. Extract 
templates/ live at
SportSphere_Source.zip on your computer. Inside, you will find a 
SportSphere folder containing
app.py , 
requirements.txt , 
README.md , 
.gitignore , and the 
templates/ folder.
2. Sign in to GitHub and click + → New repository. Name it 
sportsphere-aws (Public or Private) and click
Create repository.
3. Click uploading an existing file on GitHub, drag all items inside the extracted 
(app.py, 
requirements.txt , 
README.md , 
.gitignore , and 
SportSphere folder
templates/ ) directly into the upload area, and
click Commit changes.
4. Verify on GitHub that 
app.py and 
inside an extra folder).
templates appear right at the top level of the repository (not nested
Expected Result: Your GitHub repository root lists 
app.py , 
and 
templates/ (with 4 HTML files inside).
Verification Checklist:
No credentials, 
.env , or 
requirements.txt , 
.pem key files exist in the GitHub repository.
templates/ contains 
README.md , 
.gitignore ,
index.html , 
login.html , 
register.html , and 
dashboard.html .
Milestone 3: Configure the Hosting Environment (Amazon EC2)
Objective: Launch an Ubuntu EC2 instance with the IAM role attached, restrict network access to your IP, and
install Python dependencies.
1. Open EC2 → Instances → Launch instances in 
us-east-1 .
2. Name: 
SportSphere-Server . AMI: Ubuntu Server 24.04 LTS (Free tier eligible). Instance type: t2.micro or
t3.micro.
3. Key pair: Select an existing key pair or create a new RSA 
.pem key pair (e.g., 
sportsphere-key.pem ).
4. Under Network settings → Edit, create a Security Group named 
SportSphere-SG with two inbound rules:
Type SSH (Port 
22 ) — Source: My IP
Type Custom TCP (Port 
8000 ) — Source: My IP
5. Expand Advanced details, set IAM instance profile to 
instance.
SportSphere-EC2-Role , and click Launch
6. Wait until Instance State is Running, copy the Public IPv4 address, and connect via SSH (or EC2 Instance
Connect):
ssh -i /path/to/sportsphere-key.pem ubuntu@<EC2_PUBLIC_IP>
7. On the EC2 terminal, install Git and Python, clone your GitHub repository, create a virtual environment,
and install dependencies:
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip
git clone https://github.com/<YOUR_GITHUB_USERNAME>/sportsphere-aws.git
cd sportsphere-aws
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
Expected Result: Flask, Boto3, and Gunicorn install cleanly inside 
venv on EC2.
Verification Checklist:
Security group allows ports 
22 and 
8000 only from your IP.
EC2 instance details show IAM Role 
ls inside 
SportSphere-EC2-Role attached.
sportsphere-aws shows 
app.py and 
templates/ .
Milestone 4: Run the Website
Objective: Configure runtime environment variables and start SportSphere using Gunicorn on port 
8000 .
1. In the EC2 SSH terminal (with 
(venv) active inside 
sportsphere-aws ), export the required environment
variables (replace 
<YOUR_ACCOUNT_ID> with your AWS Account ID):
export AWS_REGION="us-east-1"
export USERS_TABLE="SportSphere_Users"
export EVENTS_TABLE="SportSphere_Events"
export BOOKINGS_TABLE="SportSphere_Bookings"
export SNS_TOPIC_ARN="arn:aws:sns:us-east-1:<YOUR_ACCOUNT_ID>:SportSphere-Alerts"
export FLASK_SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export ADMIN_SETUP_CODE="sport-admin-2026"
2. Start the application in the foreground with Gunicorn:
gunicorn --bind 0.0.0.0:8000 app:app
3. Open your browser and visit: 
http://<EC2_PUBLIC_IP>:8000 (use 
http:// , not 
4. To stop the server later, press 
Ctrl+C in the EC2 terminal.
https:// ).
Lab Security Note: This lab runs over plain HTTP for learning convenience. Use synthetic sample data only
(never real passwords or personal details). Production websites must use HTTPS with a TLS certificate (e.g.,
behind an AWS Application Load Balancer).
Expected Result: Gunicorn logs 
Listening at: http://0.0.0.0:8000 and the SportSphere home page
loads in your browser.
Verification Checklist:
http://<EC2_PUBLIC_IP>:8000 displays the SportSphere Events page.
http://<EC2_PUBLIC_IP>:8000/health returns 
Milestone 5: Test the Project
"status": "ok" and 
"dynamodb_reachable": true .
Objective: Verify every core workflow, AWS service integration, role enforcement, and error handling case.
# Test Case Steps Expected Outcome & AWS Evidence
1 Health & Latency Visit /health in browser. JSON shows dynamodb_reachable: true and
live dynamodb_latency_ms.
2 Admin Bootstrap
& Sample Seed
Register with role Administrator and
code sport-admin-2026. Log in and
click Seed 4 Sample Events + Send
Test SNS Alert.
4 events appear in DynamoDB
SportSphere_Events; test email arrives from
SNS.
3 Organizer Event
Creation
Register & log in as Organizer. Create a
new event (e.g., 20 tickets, $15.00).
Event saved in DynamoDB; SNS alert email
received; event appears on public home page.
4 Attendee Ticket
Booking & Cancel
Register & log in as Attendee. Book 2
tickets for an OPEN event, then cancel
the booking.
available_tickets drops by 2, booking
saved in SportSphere_Bookings, SNS
confirmation arrives; cancel restores 2 tickets.
5 Negative:
Duplicate Email
Try registering again with the same
email address.
Rejected with "An account with that email
already exists." (DynamoDB condition check).
6 Negative: Invalid
Admin Code &
Role
Try registering Admin with a wrong
code, or try opening /admin/seed
events as Attendee.
Wrong code rejected; Attendee blocked from
Admin actions.
7 Negative:
Overbooking
Set an event to CLOSED (as Organizer)
or try booking more tickets than
available.
Conditional DynamoDB update blocks booking
and shows a clear error banner.
Verification Checklist:
Screenshots saved of running website, DynamoDB table items, and received SNS email.
Both positive bookings and negative security/inventory checks behaved as expected.
Milestone 6: Clean Up AWS Resources
Objective: Save project evidence and delete all project-owned AWS resources in dependency order so you
incur zero ongoing charges.
1. Save Evidence & Stop App: Take screenshots of your working site, DynamoDB tables, and SNS emails.
Then press 
Ctrl+C in the EC2 SSH terminal and type 
exit .
2. Terminate EC2 Instance: In EC2 → Instances, select 
SportSphere-Server → Instance state → Terminate
instance. Wait until state becomes Terminated, then optionally delete Security Group 
SportSphere-SG .
3. Delete SNS Subscription & Topic: In SNS → Subscriptions, select your confirmed email subscription
and click Delete. Then go to SNS → Topics, select 
SportSphere-Alerts , and click Delete.
4. Delete DynamoDB Tables: In DynamoDB → Tables, delete 
SportSphere_Bookings , 
SportSphere_Events ,
and 
SportSphere_Users .
5. Delete IAM Role & Policy: In IAM → Roles, select 
→ Policies, delete 
SportSphere-App-Policy .
SportSphere-EC2-Role and click Delete. Then in IAM
Expected Result: All project-owned AWS resources are removed and your AWS billing dashboard shows no
active EC2, DynamoDB, or SNS resources for SportSphere.
Verification Checklist:
EC2 instance 
SportSphere-Server shows Terminated.
All 3 
SportSphere_* DynamoDB tables and 
SportSphere-Alerts SNS topic are deleted.
SportSphere-EC2-Role and 
SportSphere-App-Policy are deleted.
Common Troubleshooting
Symptom / Error
Likely Cause
Quick Fix
Browser times out loading
http://<IP>:8000
ResourceNotFoundException on
DynamoDB
AccessDeniedException or
NoCredentialsError
SNS alert says 
SNS_TOPIC_ARN is
Used 
https:// instead of
http:// , or Security Group
blocks port 
8000 .
Table name typo or table
created in wrong AWS region.
not set or no email arrives
Use 
http:// and verify inbound Custom
TCP port 
8000 allows your current IP.
Ensure tables exist in 
us-east-1 with
exact names: 
SportSphere_Users ,
SportSphere_Events ,
SportSphere_Bookings .
SportSphere-EC2-Role not
attached to EC2, or wrong
Account ID in IAM policy.
SNS_TOPIC_ARN not exported
before Gunicorn, or email
subscription still pending.
403 Invalid or missing CSRF
token on form submit
Gunicorn restarted or
FLASK_SECRET_KEY not set.
Attach 
SportSphere-EC2-Role under EC2
Actions → Security → Modify IAM role.
Check SNS subscription shows Confirmed,
re-export 
SNS_TOPIC_ARN , and restart
Gunicorn.
Export 
FLASK_SECRET_KEY , refresh the
page (GET), and submit the form again.
