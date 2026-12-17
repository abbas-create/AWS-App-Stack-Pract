#!/bin/bash
set -e

dnf install -y httpd php php-fpm php-mysqli mariadb105

systemctl enable --now php-fpm
systemctl enable --now httpd

echo "<h1>CSC492 Primary Web Server</h1>
<p>Availability Zone: us-east-1a</p>
<p>Status: Operational</p>" > /var/www/html/index.html