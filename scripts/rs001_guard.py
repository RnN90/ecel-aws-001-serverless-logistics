"""Aplica o aceite RS-001 do owner, datado e somente local, sem alterar resultados dos scans."""
from datetime import date, datetime, UTC
import os


def check(record, tools, environment, *, trusted_inputs, now=None, caller_environment=None):
    now = now or datetime.now(UTC)
    caller_environment = os.environ if caller_environment is None else caller_environment
    if record.get('decision') != 'RS-001' or record.get('status') != 'APPROVED_WITH_CONDITIONS':
        raise ValueError('RS-001 is not approved with conditions')
    if now.date() >= date.fromisoformat(record['expires_on']):
        raise ValueError('RS-001 expired; automatic renewal is forbidden')
    if now.date() < date.fromisoformat(record['approved_on']):
        raise ValueError('RS-001 approval is not effective yet')
    if caller_environment.get('GITHUB_ACTIONS', '').lower() == 'true':
        raise ValueError('RS-001 local acceptance does not authorize GitHub Actions')
    if not trusted_inputs:
        raise ValueError('RS-001 requires explicitly evaluated trusted local inputs')
    if any(k.startswith(('AWS_', 'AZURE_', 'ARM_')) for k in environment):
        raise ValueError('RS-001 forbids cloud credentials/configuration in the child environment')
    required = {'OTEL_SDK_DISABLED':'true', 'OTEL_TRACES_EXPORTER':'none',
                'OTEL_METRICS_EXPORTER':'none', 'OTEL_LOGS_EXPORTER':'none',
                'TRIVY_DISABLE_TELEMETRY':'true'}
    if any(environment.get(k) != v for k,v in required.items()):
        raise ValueError('RS-001 compensating telemetry controls changed')
    for name,version in record['scope']['versions'].items():
        if tools[name]['version'] != version:
            raise ValueError('RS-001 affected version changed: '+name)
    if record.get('auto_renew') is not False:
        raise ValueError('RS-001 automatic renewal is forbidden')
    if any(record.get('stop_flags', {}).values()):
        raise ValueError('RS-001 interruption/reassessment condition recorded')
    review = record['upstream_review']
    reviewed = datetime.fromisoformat(review['checked_at'])
    if not 0 <= (now-reviewed).total_seconds() <= 86400:
        raise ValueError('RS-001 upstream review is stale; recheck official releases, do not renew acceptance')
    if any(review['latest_versions'][k] != v for k,v in record['scope']['versions'].items()):
        raise ValueError('New official release requires RS-001 reassessment')
    return {'decision':'RS-001','status':'VALID_LOCAL_ONLY_TEMPORARY','expires_on':record['expires_on'],
            'risk_fixed':False,'scan_exit_codes_unchanged':True,'approval_time':record['approval_time']}
