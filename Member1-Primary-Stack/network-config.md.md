Network conmfiguration: 



Region : us-east-1 

Existing VPC CIDR: 172.31.0.0/16

Existing public subnets: six /20 subnets; use the one in us-east-1a for EC2.

Private Subnet A: Primary-Private-A, 172.31.100.0/24, us-east-1a.

Private subnet B: Primary-Private-B, 172.31.101.0/24, us-east-1b (DB Subnet Group support only)

\- Verify the private CIDRs against the actual deployment and check for overlaps in production.

\- Disable automatic public IPv4 assignment on the private subnets.

\- Internet Gateway: attached to the existing VPC.



***Route Tables:*** 



|**Route table**|**Destination** |**Target**|
|-|-|-|
|Existing Public |172.31.0.0/16|local |
|Existing Public 		<br />|0.0.0.0/0|Attached Internal Gateway |
|Primary-Private-RT|172.31.0.0/16|local|



***Security Groups:*** 



|**Group Destination** |**Direction** |**Protocol / Port**|**Source or Destination** |
|-|-|-|-|
|SG-Web|Inbound |TCP 80 (HTTP)|0.0.0.0/0|
|SG-Web|Inbound|TCP 22 (SSH)|Administrator public IP /32 (My IP)|
|SG-Web|Inbound|TCP 22 (SSH)|AWS-managed prefix list com.amazonaws.us-east-1.ec2-instance-connect|
|SG-Web|Outbound|All Traffic|0.0.0.0/0|
|SG-DB|Inbound|TCP 3306 (MySQL) |SG-Web security group ID|
|SG-DB|Outbound|All traffic|0.0.0.0/0|



