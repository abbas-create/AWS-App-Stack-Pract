#!/usr/bin/env bash
# Member 3: Configure point-in-time recovery on Member 1's EXISTING MySQL DB.
# Run only in the designated account, with approved budget and source DB.
set -euo pipefail
export AWS_PAGER=""
REGION=us-east-1

usage() {
  cat <<'EOF'
Usage:
  bash rds-resilience.sh status PRIMARY_DB
  bash rds-resilience.sh enable-backups PRIMARY_DB
  bash rds-resilience.sh restore PRIMARY_DB DR_DB

status: read-only. enable-backups: sets 1-day retention only if disabled;
  scheduled for maintenance (review pending modifications in RDS console).
restore: creates an additional billable db.t3.micro instance in us-east-1b
  from the latest restorable time; requires explicit interactive approval.
EOF
}
[[ $# -ge 2 ]] || { usage; exit 2; }
ACTION=$1
PRIMARY_DB=$2
DR_DB=${3:-}
case "$ACTION" in
  status|enable-backups) [[ $# -eq 2 ]] || { usage; exit 2; } ;;
  restore) [[ $# -eq 3 && "$PRIMARY_DB" != "$DR_DB" ]] || { usage; exit 2; } ;;
  *) usage; exit 2 ;;
esac
awsr() { aws rds "$@" --region "$REGION"; }
source_field() {
  awsr describe-db-instances --db-instance-identifier "$PRIMARY_DB" \
    --query "DBInstances[0].$1" --output text
}
ACCOUNT=$(aws sts get-caller-identity --region "$REGION" --query Account --output text)
echo "AWS account: $ACCOUNT | region: $REGION | primary: $PRIMARY_DB"
ask() {
  local ans
  read -r -p "$1 Type yes to continue: " ans
  [[ "$ans" == yes ]] || { echo "Cancelled."; exit 1; }
}
case "$ACTION" in
  status)
    awsr describe-db-instances --db-instance-identifier "$PRIMARY_DB" \
      --query 'DBInstances[0].{Identifier:DBInstanceIdentifier,Status:DBInstanceStatus,AZ:AvailabilityZone,Class:DBInstanceClass,RetentionDays:BackupRetentionPeriod,LatestRestorableTime:LatestRestorableTime,Public:PubliclyAccessible}' --output table
    ;;
  enable-backups)
    RETENTION=$(source_field BackupRetentionPeriod)
    if [[ "$RETENTION" -gt 0 ]]; then
      echo "Backups already enabled: $RETENTION day(s). No changes made."
      exit 0
    fi
    ask "Enabling backups on a previously unprotected instance can cause downtime; this change is scheduled for the maintenance window."
    awsr modify-db-instance --db-instance-identifier "$PRIMARY_DB" \
      --backup-retention-period 1 --no-apply-immediately
    echo "Check backup retention and latest restorable time after the modification is applied."
    ;;
  restore)
    [[ "$(source_field Engine)" == mysql ]] || { echo "Expected MySQL. Adapt the script with the primary owner for another engine."; exit 1; }
    [[ "$(source_field AvailabilityZone)" == us-east-1a ]] || { echo "Expected primary in us-east-1a. Verify architecture."; exit 1; }
    [[ "$(source_field DBInstanceStatus)" == available ]] || { echo "Primary not available."; exit 1; }
    LATEST=$(source_field LatestRestorableTime)
    [[ -n "$LATEST" && "$LATEST" != None ]] || { echo "No recovery point available."; exit 1; }
    SUBNET=$(source_field DBSubnetGroup.DBSubnetGroupName)
    read -r -a SECURITY_GROUPS <<< "$(source_field 'VpcSecurityGroups[].VpcSecurityGroupId')"
    [[ -n "$SUBNET" && "$SUBNET" != None && ${#SECURITY_GROUPS[@]} -gt 0 && "${SECURITY_GROUPS[0]}" != None ]] || { echo "Missing network settings."; exit 1; }
    # Verify the existing subnet group includes the required DR availability zone.
    DR_SUBNETS=$(awsr describe-db-subnet-groups --db-subnet-group-name "$SUBNET" \
      --query "DBSubnetGroups[0].Subnets[?SubnetAvailabilityZone.Name=='us-east-1b'].SubnetIdentifier" --output text)
    [[ -n "$DR_SUBNETS" && "$DR_SUBNETS" != None ]] || { echo "DB subnet group lacks us-east-1b."; exit 1; }
    PARAM_GROUP=$(source_field 'DBParameterGroups[0].DBParameterGroupName')
    echo "Latest restorable time reported: $LATEST"
    ask "This creates billable database $DR_DB in us-east-1b. Confirm the team budget and that this identifier is new."
    awsr restore-db-instance-to-point-in-time \
      --source-db-instance-identifier "$PRIMARY_DB" \
      --target-db-instance-identifier "$DR_DB" \
      --use-latest-restorable-time --availability-zone us-east-1b \
      --db-instance-class db.t3.micro --no-multi-az --no-publicly-accessible \
      --db-subnet-group-name "$SUBNET" --vpc-security-group-ids "${SECURITY_GROUPS[@]}" \
      --db-parameter-group-name "$PARAM_GROUP" --storage-type gp3 \
      --no-deletion-protection
    echo "Restore requested. Check the RDS console until $DR_DB is Available."
    echo "Validate the application data and endpoint before any cutover."
    ;;
esac
