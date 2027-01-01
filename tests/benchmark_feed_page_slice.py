#!/usr/bin/env python3
"""Compare the exact feed page projection with a materialized ID window.
Only synthetic PostGIS fixture; no application database or runtime setting changes.
"""
from pathlib import Path
import argparse
import hashlib
import json
import statistics
from benchmark_feed_sql import (
    IsolatedPostgres, extract_sql, fixture_sql, scenarios, checked_results,
    COUNT_TYPES, execute, sections, mark, EXPLAIN, parse_plan,
)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('tests/page-slice-benchmark-results'))
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    count,original=extract_sql(root)
    prefix='SELECT instamaps_v3.post_json(p.id,$1)'
    assert original.startswith(prefix)
    # Materialize only the requested IDs and their order keys. Hydration runs once
    # per returned row, not for thousands of rows skipped by OFFSET.
    candidate=('WITH page_ids AS MATERIALIZED (SELECT p.id,p.created_at'+original[len(prefix):]+
      ') SELECT instamaps_v3.post_json(id,$1) FROM page_ids ORDER BY created_at DESC,id DESC')
    cases=scenarios(60000)
    selected=['anon_feed','auth_feed','own_profile','geo_bbox','auth_geo_bbox','rare_tag','rare_text','deep_offset']
    args.output.mkdir(parents=True,exist_ok=True)
    pg=IsolatedPostgres()
    try:
        pg.start()
        for migration in sorted((root/'backend/rust-api/migrations').glob('*.sql')):
            pg.sql(migration.read_text(),timeout=60)
        pg.sql(fixture_sql(60000),timeout=300)
        old=checked_results(pg,count,original,cases)
        new=checked_results(pg,count,candidate,cases)
        assert old==new,'Requested slice changed ordered JSON, total count or private visibility'
        types=','.join(COUNT_TYPES+['bigint','bigint'])
        script=f"SET plan_cache_mode='auto';\nPREPARE original({types}) AS {original};\nPREPARE candidate({types}) AS {candidate};\n"
        # Same mixed prepared session and paired order alternation. Warm both plans.
        for _ in range(2):
            for name in selected:
                for plan in ('original','candidate'):
                    script+=execute(plan,cases[name])+';\n'
        for sample in range(5):
            for name in selected:
                plans=('original','candidate') if sample%2==0 else ('candidate','original')
                for plan in plans:
                    script+=mark(f'{sample}/{name}/{plan}')+EXPLAIN+execute(plan,cases[name])+';\n'
        readings=sections(pg.sql(script,timeout=240))
        summary=['# Deferred feed-page hydration benchmark','',
                 'PostGIS synthetic 60,000 posts; 19 scenarios: exact JSON, total and visibility match across all plan modes.',
                 'Warm paired samples (5 per case), planning+execution p50 in milliseconds. No HTTP, Redis or network timing.','',
                 '| Case | Existing | Slice first | Relative reduction |','|---|---:|---:|---:|']
        values={}
        for name in selected:
            observations={}
            for plan in ('original','candidate'):
                rows=[parse_plan(readings[f'{sample}/{name}/{plan}']) for sample in range(5)]
                observations[plan]=rows
            old_ms=statistics.median(r['planning_ms']+r['execution_ms'] for r in observations['original'])
            new_ms=statistics.median(r['planning_ms']+r['execution_ms'] for r in observations['candidate'])
            gain=100*(old_ms-new_ms)/max(old_ms,1e-6)
            values[name]={'original_p50_ms':old_ms,'candidate_p50_ms':new_ms,'reduction_pct':gain,'observations':observations}
            summary.append(f'| {name} | {old_ms:.3f} | {new_ms:.3f} | {gain:+.1f}% |')
        summary+=['','Diagnostic only: no runtime change until material improvement and real API regression validation.']
        (args.output/'report.json').write_text(json.dumps({'original':original,'candidate':candidate,'equivalent':old,'values':values,
            'sql_sha256':hashlib.sha256(original.encode()).hexdigest()},ensure_ascii=False,indent=2)+'\n')
        text='\n'.join(summary)+'\n'
        (args.output/'summary.md').write_text(text)
        print(text)
    finally:
        pg.close()

if __name__=='__main__':main()
