import mysql.connector
from dotenv import load_dotenv
import os

# Load environment variables
load_dotenv()

try:
    # Connect to database
    conn = mysql.connector.connect(
        host=os.getenv('MYSQL_HOST'),
        user=os.getenv('MYSQL_USER'),
        password=os.getenv('MYSQL_PASSWORD'),
        database=os.getenv('MYSQL_DB')
    )
    
    cursor = conn.cursor(dictionary=True)
    
    # Check all users
    cursor.execute("SELECT id, username, user_type, approved, organization_name FROM users")
    users = cursor.fetchall()
    print("Users in database:")
    for user in users:
        print(f"  ID: {user['id']}, Username: {user['username']}, Type: {user['user_type']}, Approved: {user['approved']}, Org: {user['organization_name']}")
    
    print("\nRegistration requests:")
    cursor.execute("SELECT id, user_id, user_type, organization_name, status FROM registration_requests")
    requests = cursor.fetchall()
    for request in requests:
        print(f"  Request ID: {request['id']}, User ID: {request['user_id']}, Type: {request['user_type']}, Org: {request['organization_name']}, Status: {request['status']}")
    
    cursor.close()
    conn.close()
    
except Exception as e:
    print(f"Error connecting to database: {e}")