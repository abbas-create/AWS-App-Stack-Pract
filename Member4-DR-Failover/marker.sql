-- Future authorized drill only. Run once on the isolated 1a source before
-- taking the recovery point. Use a writer, never change the webapp grants.
USE studentdb;
SET SESSION time_zone = '+00:00';
SET @marker = CONCAT('M4-', DATE_FORMAT(UTC_TIMESTAMP(6), '%Y%m%dT%H%i%s%fZ'));
START TRANSACTION;
SET @before_utc = UTC_TIMESTAMP(6);
INSERT INTO students (name, major) VALUES (@marker, 'DR verification');
SET @marker_id = LAST_INSERT_ID();
COMMIT;
SET @ack_utc = UTC_TIMESTAMP(6);
SELECT @marker AS marker_name, @marker_id AS marker_id,
       DATE_FORMAT(@before_utc, '%Y-%m-%dT%H:%i:%s.%fZ') AS before_utc,
       DATE_FORMAT(@ack_utc, '%Y-%m-%dT%H:%i:%s.%fZ') AS ack_utc
  FROM students
 WHERE id = @marker_id AND name = @marker AND major = 'DR verification';
