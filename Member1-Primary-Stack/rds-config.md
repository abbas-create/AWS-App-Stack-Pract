
| DB instance identifier ->  primary-database |
| Engine ->  MySQL (supported 8.x release) |
| Creation method -> Full configuration |
| Template -> Dev/Test or Sandbox |
| Deployment -> Single-AZ DB instance |
| Region / AZ -> us-east-1 / us-east-1a |
| Instance class -> db.t3.micro |
| Storage -> 20 GiB gp3, autoscaling disabled |
| Master username -> admin |
| Credentials -> Self-managed; choose a new strong password |
| VPC -> Existing 172.31.0.0/16 VPC |
| DB subnet group -> primary-db-subnet-group |
| DB subnet group members -> Primary-Private-A and Primary-Private-B |
| Public access -> No |
| Security group -> SG-DB |
| Port -> 3306 |
| Initial database -> studentdb |
| Authentication -> Password |
| Enhanced monitoring -> Disabled |
| Database Insights -> Standard |
| Automated backups -> Enabled; 1-day retention initially, coordinate with backup owner |
| Log exports -> None unless needed |