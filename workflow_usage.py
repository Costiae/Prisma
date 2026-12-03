"""Provider measurements and media units attributed to workflow runs."""

import json

from generation_log import measured_usage


class WorkflowUsage:
    def __init__(self, pipeline):
        self.pipeline = pipeline
        self.library = pipeline.library

    def read(self, data):
        project = data['project_id']
        self.pipeline.resources.project_record(project)
        with self.library.connection() as db:
            rows = db.execute("""
                SELECT id, metadata FROM records
                WHERE project_id=? AND kind='workflow-run' AND (? IS NULL OR id=?)
                  AND (? IS NULL OR json_extract(metadata,'$.instance')=?)
                ORDER BY rowid DESC LIMIT 100
                """, (project, data.get('run_id'), data.get('run_id'), data.get('node'), data.get('node'))).fetchall()
            runs = []
            for row in rows:
                meta = json.loads(row['metadata'])
                requests = []
                provider = meta.get('provider_run_id')
                if provider:
                    requests = [json.loads(item['snapshot']) for item in db.execute(
                        """SELECT snapshot FROM generation_requests
                           JOIN generation_runs ON generation_runs.id=generation_requests.run_id
                           WHERE run_id=? AND project=? ORDER BY generation_requests.rowid""", (provider, project))]
                runs.append(self._report(row['id'], meta, requests))

        by_id = {row['id']: row for row in runs}
        by_job = {row['job_id']: row for row in runs if row.get('job_id')}
        for publication in self.pipeline.approved({'project_id': project}, include_inactive=True)['items']:
            direct = by_id.get(publication.get('run_id'))
            for ref in publication['references']:
                attributed = direct
                if ref['kind'] == 'asset':
                    try:
                        asset = self.library.get('asset', ref['id'])['metadata']
                    except FileNotFoundError:
                        continue
                    generation = asset.get('generation') or {}
                    attributed = by_job.get(generation.get('job_id'), direct)
                elif ref['kind'] == 'job':
                    attributed = by_job.get(ref['id'], direct)
                if attributed:
                    link = dict(kind=ref['kind'], id=ref['id'], node=publication['node'], version=publication['id'])
                    if link not in attributed['approved']:
                        attributed['approved'].append(link)
        totals = {key: sum(run[key] for run in runs) for key in (
            'provider_calls', 'retries', 'cached_batches', 'estimated_input_tokens', 'unknown_usage_calls',
            'inflight_output_token_limit', 'speech_characters', 'images_requested', 'images_written',
            'audio_requested_seconds', 'audio_imported_seconds')}
        totals['reported_tokens'] = measured_usage({'usage': run['reported_tokens']} for run in runs)
        return {'rows': runs, 'totals': totals}

    def _report(self, ident, meta, requests):
        issued = [item for item in requests if item['phase'] != 'cached']
        text = [item for item in issued if item.get('operation') in ('/chat/completions', '/messages')]
        speech = [item for item in issued if item.get('operation') == '/audio/speech']
        audio = meta.get('result', {}).get('audio', {}).get('generation', {}) if meta['operation'] == 'production_audio_take' else {}
        retries = sum(len(item.get('retries', [])) for item in issued)
        usage = dict(id=ident, node=meta['instance'], operation=meta['operation'], state=meta['state'], approved=[],
                     reported_tokens=measured_usage(text), provider_calls=len(issued) + retries + bool(audio.get('request')), retries=retries,
                     cached_batches=len(requests) - len(issued),
                     estimated_input_tokens=sum((item.get('prompt_chars', 0) + 3) // 4
                                                for item in text if not item.get('usage')),
                     unknown_usage_calls=sum(not item.get('usage') for item in text) + retries,
                     inflight_output_token_limit=sum(item.get('max_tokens') or 0 for item in text if meta['state'] == 'running'
                                                    and item['phase'] not in ('completed', 'failed', 'interrupted')),
                     speech_characters=sum(item.get('prompt_chars', 0) for item in speech),
                     audio_requested_seconds=audio.get('requested_seconds', 0), audio_imported_seconds=audio.get('audio_seconds', 0),
                     images_requested=0, images_written=0)
        if meta.get('job_id'):
            usage['job_id'] = meta['job_id']
            try:
                job = self.pipeline.jobs.get(meta['job_id']) if self.pipeline.jobs else {}
            except FileNotFoundError:
                job = {}
            if job.get('kind') == 'generate':
                usage.update(images_requested=job['options'].get('count', 0), images_written=len(job.get('images', ())),
                             state=job['state'])
                if job.get('provider_request'):
                    usage['provider_calls'] += 1
        return usage
