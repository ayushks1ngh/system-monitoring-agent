# Runbook: Disk Full / Disk Pressure

## When to use
Disk usage exceeds 80% (warning) or 90% (critical) on any mount.

## Investigation Steps
1. Check all disk mounts: `get_disk_usage_all()`
2. Find large files: `search_logs(query="No space left on device")`
3. Check if log rotation is working
4. Check for large temp files in /tmp and /var/tmp

## Decision Tree
- If /tmp is full → clear old temp files
- If /var/log is full → rotate/compress logs
- If data volume is full → capacity issue, need volume expansion
- If container overlay is full → prune unused images/containers

## Remediation
- Temp files: `clear_tmp_files(older_than_hours=24)`
- Logs: rotate and compress (manual or cron)
- Docker: `docker system prune` (manual)
- Volume: expand PVC (approval required)
