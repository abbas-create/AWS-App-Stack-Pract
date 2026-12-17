-- Run as the RDS administrator on a new deployment.
-- Run the INSERT only once to avoid duplicate sample records.
CREATE DATABASE IF NOT EXISTS studentdb;
USE studentdb;

CREATE TABLE IF NOT EXISTS students (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    major VARCHAR(100) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO students (name, major)
VALUES
('Ahmed', 'Computer Science'),
('Ali', 'Finance'),
('Mohammed', 'Engineering'),
('Hassan', 'Information Technology'),
('Abdullah', 'Cybersecurity');

SELECT * FROM students;

-- Separately execute these statements interactively, replacing the password.
-- Do not commit the real password.
-- CREATE USER 'webapp'@'%' IDENTIFIED BY 'YOUR_STRONG_APP_PASSWORD';
-- GRANT SELECT ON studentdb.students TO 'webapp'@'%';
-- SHOW GRANTS FOR 'webapp'@'%';