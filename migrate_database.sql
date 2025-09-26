-- Database Migration Script for Career Advisor Enhanced Registration System

-- Add columns to existing users table
ALTER TABLE users 
ADD COLUMN user_type ENUM('student', 'company', 'college', 'admin') DEFAULT 'student',
ADD COLUMN approved BOOLEAN DEFAULT FALSE,
ADD COLUMN approval_date TIMESTAMP NULL,
ADD COLUMN approved_by INT NULL,
ADD COLUMN organization_name VARCHAR(200) NULL,
ADD COLUMN organization_address TEXT NULL,
ADD COLUMN contact_person VARCHAR(100) NULL,
ADD COLUMN phone VARCHAR(20) NULL,
ADD COLUMN website VARCHAR(200) NULL,
ADD COLUMN description TEXT NULL;

-- Add foreign key constraint (separate command to avoid issues)
ALTER TABLE users 
ADD FOREIGN KEY (approved_by) REFERENCES users(id);

-- Create registration_requests table
CREATE TABLE IF NOT EXISTS registration_requests (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    user_type ENUM('company', 'college') NOT NULL,
    organization_name VARCHAR(200) NOT NULL,
    organization_address TEXT,
    contact_person VARCHAR(100),
    phone VARCHAR(20),
    email VARCHAR(120),
    website VARCHAR(200),
    description TEXT,
    documents_submitted TEXT,
    status ENUM('pending', 'approved', 'rejected') DEFAULT 'pending',
    reviewed_by INT NULL,
    reviewed_at TIMESTAMP NULL,
    remarks TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
    FOREIGN KEY (reviewed_by) REFERENCES users(id)
);

-- Create notifications table
CREATE TABLE IF NOT EXISTS notifications (
    id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    message TEXT NOT NULL,
    type ENUM('approval', 'rejection', 'general') DEFAULT 'general',
    is_read BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

-- Create default admin user (password: admin123)
-- Password hash generated using Werkzeug: generate_password_hash('admin123')
INSERT INTO users (username, email, password_hash, user_type, approved) 
VALUES ('admin', 'admin@careeradvisor.com', '$2b$12$LQv3c1yqBWVHxkd0LHAkCOYz6TtxMQJqhN8/LewdBPj/RK.PZvO.S', 'admin', TRUE);

-- Update existing users to have user_type = 'student' for clarity
UPDATE users SET user_type = 'student' WHERE user_type = 'student' OR user_type IS NULL;