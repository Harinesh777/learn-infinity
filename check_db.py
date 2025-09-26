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
    
    cursor = conn.cursor()
    
    # Check if users table exists
    cursor.execute("SHOW TABLES LIKE 'users'")
    table_exists = cursor.fetchone()
    
    if table_exists:
        print("Users table exists")
        # Describe the users table
        cursor.execute("DESCRIBE users")
        columns = cursor.fetchall()
        print("Current columns in users table:")
        for column in columns:
            print(f"  {column[0]}: {column[1]} {column[2]}")
    else:
        print("Users table does not exist")
        
    # Check if registration_requests table exists
    cursor.execute("SHOW TABLES LIKE 'registration_requests'")
    table_exists = cursor.fetchone()
    
    if table_exists:
        print("\nRegistration_requests table exists")
    else:
        print("\nRegistration_requests table does not exist")
        
    # Check if notifications table exists
    cursor.execute("SHOW TABLES LIKE 'notifications'")
    table_exists = cursor.fetchone()
    
    if table_exists:
        print("Notifications table exists")
    else:
        print("Notifications table does not exist")
    
    cursor.close()
    conn.close()
    
except Exception as e:
    print(f"Error connecting to database: {e}")