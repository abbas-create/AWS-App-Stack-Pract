CSC492 — Member 1: Primary AZ Stack
Objective
Deploy a primary EC2 web server and RDS MySQL database in us-east-1a and populate fictional student application data. The PHP website reads the records from RDS.

Architecture: Internet → Internet Gateway → public EC2 (Apache/PHP) → private RDS MySQL (TCP 3306). All resources are in us-east-1. The DB subnet group also includes a supporting subnet in us-east-1b; no second database is deployed by Member 1.
Files
- network-config.md: VPC, subnets, route tables and security groups.
- ec2-config.md: EC2 deployment settings.
- rds-config.md: RDS deployment settings.
- user-data.sh: original EC2 initialization script.
- database.sql: schema and fictional sample data.
- index.php: dynamic website.
- db.example.php: safe configuration template.
- .gitignore: excludes common secret files.
Production integration (manual deployment)
The lead member must recreate the infrastructure in the designated production Learner Lab account. These files are source code and manual configuration instructions, not an automated CloudFormation template or an export of existing AWS resources.
1. Check Vocareum budget. Select us-east-1. Reuse the existing VPC and configure networking and security groups as described in network-config.md.
2. Launch the EC2 instance using ec2-config.md, LabInstanceProfile and user-data.sh in Advanced details. Verify the initial HTTP page.
3. Create the DB subnet group and Single-AZ RDS instance using rds-config.md. Choose new credentials privately and copy the new RDS endpoint.
4. Connect to EC2 using an authorized connection method. Transfer database.sql, index.php and db.example.php to the EC2 user's home directory (for example via authorized SCP or by copying file contents in the terminal). Do not put secrets into GitHub.
5. From the EC2 terminal, run (replace YOUR-RDS-ENDPOINT):
   mysql -h YOUR-RDS-ENDPOINT -P 3306 -u admin -p < database.sql
   mysql -h YOUR-RDS-ENDPOINT -P 3306 -u admin -p
   Run database.sql once on a new database. In the interactive MySQL session, create the restricted website user with a new strong password (replace the placeholder before executing):
   CREATE USER 'webapp'@'%' IDENTIFIED BY 'YOUR_STRONG_APP_PASSWORD';
   GRANT SELECT ON studentdb.students TO 'webapp'@'%';
   SHOW GRANTS FOR 'webapp'@'%';
   EXIT;
6. Install the private configuration and application from the directory containing the transferred files:
   sudo install -d -o root -g apache -m 750 /etc/csc492
   sudo install -o root -g apache -m 640 db.example.php /etc/csc492/db.php
   sudo nano /etc/csc492/db.php
   Replace the endpoint and webapp password placeholders with the production values. Save and exit. The actual configuration stays outside the public web directory.
   sudo install -o root -g root -m 644 index.php /var/www/html/index.php
   sudo rm -f /var/www/html/index.html
   sudo systemctl restart php-fpm httpd
   curl -I http://localhost/index.php
7. Visit http://YOUR-EC2-PUBLIC-IP/index.php. Verify HTTP 200 and all five sample records. Capture evidence of the website, SQL results, AZ, instance sizes, IAM profile and network settings. Do not capture passwords.
Learner Lab compliance
- Individual allocation: $100; designated production account project limit: $50.
- Check Vocareum budget; capture screenshots at $10, $25 and $40 when reached. Do not spend simply to reach a milestone.
- Use existing LabInstanceProfile for EC2 and LabRole for supported services when applicable. Do not create IAM users, groups or custom roles.
- Use micro instances, one assigned Region, no NAT Gateway or load balancer for this stack.
- Develop in individual sandboxes, share code in GitHub, integrate in the lead member's account. Do not share Canvas credentials.
- Coordinate with the lead before stopping shared resources. Stop EC2 and temporarily stop RDS when idle, then End Lab. Persistent storage and applicable backup charges continue; RDS restarts automatically after seven days stopped.
Verification notes
This package reconstructs the previously discussed Member 1 setup. Actual subnet CIDRs, resource names, engine version, instance sizes, storage and permissions must be verified in the AWS console. No live credentials or account-specific resource IDs are included. The package has not been deployed or tested in the production Learner Lab. The PHP application includes basic database failure handling and deterministic record ordering as minor improvements to the earlier example.