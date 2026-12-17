r, created_at FROM students ORDER BY id');
} catch (mysqli_sql_exception $e) {<?php
mysqli_report(MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT);
$config = require '/etc/csc492/db.php';
try {
    $conn = new mysqli($config['host'], $config['user'], $config['password'], $config['database']);
    $conn->set_charset('utf8mb4');
    $result = $conn->query('SELECT id, name, majo
    http_response_code(503);
    exit('Database connection unavailable.');
}
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>CSC492 Primary Stack</title>
    <style>
        body { font-family: Arial, sans-serif; margin: 40px; background: #f4f6f9; }
        table { border-collapse: collapse; width: 100%; background: white; }
        th, td { padding: 12px; border: 1px solid #ddd; text-align: left; }
        th { background: #232f3e; color: white; }
    </style>
</head>
<body>
<h1>CSC492 Student Management System</h1>
<p>Primary Availability Zone: us-east-1a</p>
<p style="color:green;">Database connected successfully</p>
<table>
    <tr><th>ID</th><th>Name</th><th>Major</th><th>Date Created</th></tr>
    <?php while ($row = $result->fetch_assoc()): ?>
    <tr>
        <td><?= (int)$row['id'] ?></td>
        <td><?= htmlspecialchars($row['name']) ?></td>
        <td><?= htmlspecialchars($row['major']) ?></td>
        <td><?= htmlspecialchars($row['created_at']) ?></td>
    </tr>
    <?php endwhile; ?>
</table>
</body>
</html>
<?php $conn->close(); ?>