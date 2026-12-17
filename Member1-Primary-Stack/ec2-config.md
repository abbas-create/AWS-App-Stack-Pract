Name: Primary-Web-Server
Region:us-east-1
Availability Zone: us-east-1a
AMI: Amazon Linux 2023, x86_64
Instance type: t3.micro 
Key pair: Vockey
VPC: Existing 172.31.0.0 VPC (Primary-VPC)
Subnet:Public subnet in us-east-1a
Auto-assign IPv4 Address: Enabled
Security group: SG-Web
IAM instance profile:LabInstanceProfile
Root Storage: 8 GiB gp3
User Data: user_data.sh