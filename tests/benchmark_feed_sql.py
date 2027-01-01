#!/usr/bin/env python3
"""Diagnostic for PostgreSQL cached generic plans on the *actual* InstaMaps feed SQL.

Starts a private disposable PostGIS container, loads real migrations and synthetic
fixtures, compares exact output and records server-side EXPLAIN (ANALYZE, BUFFERS).
Never connects to a configured application database, Docker Compose, or host port.
No runtime changes or automatic performance acceptance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random
import re
import secrets
import statistics
import subprocess
import time
import uuid

IMAGE = "postgis/postgis:16-3.5"
DB = "instamaps_bench"
MARKER = "@@@BENCH "
MODES = ("auto", "force_generic_plan", "force_custom_plan")
COUNT_TYPES = ["bigint", "boolean", "text", "bigint", "text", "text", "text[]",
               "float8", "float8", "float8", "float8", "text", "float8", "float8", "float8"]


def run(cmd, *, input=None, timeout=240, check=True):
    result = subprocess.run(cmd, input=input, text=True, capture_output=True,
                            timeout=timeout, check=False)
    if check and result.returncode:
        # Never print command arguments/environment (contains a fixture-only random password).
        raise RuntimeError(f"{cmd[0]} exited {result.returncode}: {result.stderr[-1800:]}")
    return result


class IsolatedPostgres:
    def __init__(self):
        self.name = f"instamaps-query-bench-{uuid.uuid4().hex[:12]}"
        self.created = False

    def start(self):
        password = secrets.token_hex(24)
        run(["docker", "run", "--detach", "--name", self.name, "--network", "none",
             "--label", "instamaps.query-benchmark=true", "--cpus", "2", "--memory", "2g",
             "--shm-size", "256m", "-e", "POSTGRES_USER=bench", "-e", f"POSTGRES_DB={DB}",
             "-e", f"POSTGRES_PASSWORD={password}", "-e", f"PGPASSWORD={password}",
             IMAGE, "postgres", "-c", "statement_timeout=30000"], timeout=360)
        self.created = True
        self.wait()

    def wait(self):
        deadline = time.monotonic()+120
        while time.monotonic()<deadline:
            # TCP localhost avoids connecting to the image's temporary initdb server.
            ready = run(["docker", "exec", self.name, "pg_isready", "-h", "127.0.0.1",
                         "-U", "bench", "-d", DB], check=False, timeout=10)
            if ready.returncode == 0:
                try:
                    if self.sql("SELECT 1;", timeout=10).strip()=="1":
                        return
                except RuntimeError:
                    pass
            time.sleep(1)
        raise TimeoutError("Disposable PostGIS did not become ready")

    def sql(self, text, *, timeout=210):
        return run(["docker","exec","-i",self.name,"psql","-X","-qAt",
                    "-v","ON_ERROR_STOP=1","-h","127.0.0.1","-U","bench","-d",DB],
                   input=text, timeout=timeout).stdout

    def restart(self):
        # Shared buffers and backend prepared plans reset; OS page cache is intentionally untouched.
        run(["docker","restart","-t","20",self.name], timeout=70)
        self.wait()

    def close(self):
        if self.created:
            # Only the unique container made by this invocation and its anonymous volumes.
            result=run(["docker","rm","-f","-v",self.name], check=False, timeout=45)
            if result.returncode:
                print(f"WARNING: could not remove private fixture container {self.name}")


def extract_sql(repo: Path):
    text=(repo/"backend/rust-api/src/posts.rs").read_text()
    m=re.search(r'const FILTER:&str="(.*?)";',text,re.S)
    assert m, "Canonical feed FILTER changed; re-audit benchmark, do not silently use old SQL"
    assert 'format!("SELECT count(*){FILTER}")' in text
    assert 'format!("SELECT instamaps_v3.post_json(p.id,$1){FILTER} ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17")' in text
    predicate=m.group(1)
    assert sorted(set(map(int,re.findall(r'\$(\d+)',predicate))))==list(range(1,16))
    count="SELECT count(*)"+predicate
    page="SELECT instamaps_v3.post_json(p.id,$1)"+predicate+" ORDER BY p.created_at DESC,p.id DESC LIMIT $16 OFFSET $17"
    return count,page


def fixture_sql(n: int) -> str:
    # Entirely fictitious; fixed distributions, IDs, geography, timestamp ties,
    # enough related rows to exercise the exact read-model function.
    return f"""
SET synchronous_commit=off;
INSERT INTO instamaps_v3.users(id,username,email,password_hash,bio,is_active,created_at)
SELECT g,'bench_user_'||g,'bench_'||g||'@example.invalid','not-a-login-hash','Synthetic fixture',
       g=1 OR g%19<>0,TIMESTAMPTZ '2026-01-01'
FROM generate_series(1,2000) g;

INSERT INTO instamaps_v3.posts(id,author_id,title,description,place_name,category,tags,status,location,views,is_edited,created_at,updated_at)
SELECT g,CASE WHEN g%31=0 THEN 1 ELSE 2+((g::bigint*97)%1999) END,
       CASE WHEN g%113=0 THEN 'Rare blue lighthouse ' WHEN g%149=0 THEN 'Literal 50%_! sign ' ELSE 'City photo ' END || g,
       CASE WHEN g%113=0 THEN 'Synthetic lighthouse near water' ELSE 'Synthetic photo description '||g END,
       CASE WHEN g%23=0 THEN 'Example waterfront' ELSE NULL END,
       (ARRAY['Nature','City','Travel'])[1+g%3],
       CASE WHEN g%97=0 THEN ARRAY['RareTag','Forest','Nature']
            WHEN g%5=0 THEN ARRAY['Forest','Nature'] ELSE ARRAY['City','Travel'] END,
       CASE WHEN g%10=0 THEN 'draft' WHEN g%20=1 THEN 'archived' ELSE 'published' END,
       CASE WHEN g%11=0 AND (g%10=0 OR g%20=1) THEN NULL
            WHEN g%101=0 THEN ST_SetSRID(ST_MakePoint(CASE WHEN g%2=0 THEN 179.5 ELSE -179.5 END, (g%15)-7),4326)
            WHEN g%23=0 THEN ST_SetSRID(ST_MakePoint(7.42+(g%100)*0.0002,43.73+((g::bigint*17)%100)*0.0002),4326)
            ELSE ST_SetSRID(ST_MakePoint(((g::bigint*104729)%360000)/1000.0-180, ((g::bigint*130363)%160000)/1000.0-80),4326) END,
       g%300, g%23=0,
       TIMESTAMPTZ '2026-01-01'+(g/4)*interval '1 minute',
       TIMESTAMPTZ '2026-01-01'+(g/4)*interval '1 minute'
FROM generate_series(1,{n}) g;

INSERT INTO instamaps_v3.media(id,owner_id,relative_path,width,height)
SELECT md5('bench-media-'||p.id)::uuid,p.author_id,(md5('bench-media-'||p.id)::uuid)::text||'.jpg',640,480
FROM instamaps_v3.posts p WHERE p.id%3=0;
INSERT INTO instamaps_v3.post_images(post_id,media_id,position)
SELECT p.id,md5('bench-media-'||p.id)::uuid,0 FROM instamaps_v3.posts p WHERE p.id%3=0;

INSERT INTO instamaps_v3.likes(post_id,user_id)
SELECT p.id,1+((p.id*17+k*101)%2000)
FROM instamaps_v3.posts p CROSS JOIN generate_series(1,3) k WHERE p.id%2=0
ON CONFLICT DO NOTHING;
INSERT INTO instamaps_v3.likes(post_id,user_id)
SELECT id,1 FROM instamaps_v3.posts WHERE id%3=0 ON CONFLICT DO NOTHING;
INSERT INTO instamaps_v3.bookmarks(user_id,post_id)
SELECT 1,id FROM instamaps_v3.posts WHERE id%4=0 ON CONFLICT DO NOTHING;

INSERT INTO instamaps_v3.comments(post_id,user_id,text,created_at,edited_at)
SELECT p.id,1+((p.id*13+k*53)%2000),'Synthetic comment '||k,
       p.created_at+k*interval '1 second',CASE WHEN k=3 THEN p.created_at+interval '4 seconds' END
FROM instamaps_v3.posts p CROSS JOIN generate_series(1,3) k WHERE p.id%4=0;

VACUUM (ANALYZE, FREEZE) instamaps_v3.users;
VACUUM (ANALYZE, FREEZE) instamaps_v3.posts;
VACUUM (ANALYZE, FREEZE) instamaps_v3.media;
VACUUM (ANALYZE, FREEZE) instamaps_v3.post_images;
VACUUM (ANALYZE, FREEZE) instamaps_v3.likes;
VACUUM (ANALYZE, FREEZE) instamaps_v3.bookmarks;
VACUUM (ANALYZE, FREEZE) instamaps_v3.comments;
CHECKPOINT;
"""


def arguments(*, viewer=0, own=False, status=None, author=None, search=None, category=None,
              tags=(), bbox=None, polygon=None, radius=None, limit=20, offset=0):
    return [viewer, own, status, author, search, category, list(tags),
            *(bbox or (None,)*4), polygon, *(radius or (None,)*3), limit, offset]


def scenarios(n):
    return {
        "anon_feed": arguments(),
        "auth_feed": arguments(viewer=1),
        "own_profile": arguments(viewer=1,own=True,author=1),
        "own_drafts": arguments(viewer=1,own=True,status="draft",author=1),
        "other_profile": arguments(viewer=1,author=2),
        "inactive_author": arguments(author=19),
        "geo_bbox": arguments(bbox=(7.426,43.736,7.432,43.742)),
        "auth_geo_bbox": arguments(viewer=1,bbox=(7.426,43.736,7.432,43.742)),
        "antimeridian": arguments(bbox=(179,-10,-179,10)),
        "rare_tag": arguments(tags=("RareTag",)),
        "multi_tag_casefold": arguments(tags=("FOREST","nature")),
        "rare_text": arguments(search="%rare blue lighthouse%"),
        "literal_wildcards": arguments(search="%50!%!_!!%"),
        "category": arguments(category="Nature"),
        "polygon": arguments(polygon="POLYGON((7.426 43.736,7.432 43.736,7.432 43.742,7.426 43.742,7.426 43.736))"),
        "radius": arguments(radius=(7.43,43.74,500.0)),
        "deep_offset": arguments(offset=min(10000,n//5)),
        "empty_page": arguments(search="%rare blue lighthouse%",offset=n//2),
        "no_match": arguments(search="%fixture-no-such-text-99201%"),
    }


def literal(v):
    # All inputs are generated by this script, never user parameters.
    if v is None:
        return "NULL"
    if isinstance(v,bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v,(int,float)):
        return str(v)
    if isinstance(v,list):
        return "ARRAY["+ ",".join(literal(x) for x in v)+"]::text[]"
    return "'"+v.replace("'","''")+"'"


def execute(name, args):
    binds=args[:15] if name=="feed_count" else args
    return f"EXECUTE {name}({','.join(literal(v) for v in binds)})"


def prepare(count, page, mode):
    assert mode in MODES
    return (f"SET plan_cache_mode='{mode}';\n"
            f"PREPARE feed_count({','.join(COUNT_TYPES)}) AS {count};\n"
            f"PREPARE feed_page({','.join(COUNT_TYPES+['bigint','bigint'])}) AS {page};\n")


def mark(label):
    return f"\\echo {MARKER}{label}\n"


def sections(output):
    result={}
    key=None
    for line in output.splitlines():
        if line.startswith(MARKER):
            key=line[len(MARKER):].strip()
            assert key not in result, key
            result[key]=[]
        elif key is not None and line.strip():
            result[key].append(line)
    return {k:"\n".join(v) for k,v in result.items()}


def checked_results(pg,count,page,cases):
    all_results={}
    for mode in MODES:
        script=prepare(count,page,mode)
        for name,args in cases.items():
            script+=mark(name+"/count")+execute("feed_count",args)+";\n"
            script+=mark(name+"/rows")+execute("feed_page",args)+";\n"
        parts=sections(pg.sql(script))
        results={}
        for name,args in cases.items():
            total=int(parts[name+"/count"])
            rows=[json.loads(line) for line in parts[name+"/rows"].splitlines() if line]
            assert len(rows)<=args[15]
            assert len({r["id"] for r in rows})==len(rows)
            assert all(r["status"]=="published" or (args[1] and r["author_id"]==args[0]) for r in rows), (mode,name,"visibility leak")
            assert all(args[3] is None or r["author_id"]==args[3] for r in rows)
            assert all(args[2] is None or r["status"]==args[2] for r in rows)
            if not args[0]:
                assert all(not r["liked_by_me"] and not r["bookmarked_by_me"] for r in rows)
            order=[(r["created_at"],r["id"]) for r in rows]
            assert order==sorted(order,reverse=True), (mode,name,"ordering")
            assert len(rows)==min(args[15],max(0,total-args[16])), (mode,name,total,len(rows))
            results[name]={"total_count":total,"total_pages":(total+args[15]-1)//args[15],"posts":rows}
        all_results[mode]=results
    baseline=all_results["auto"]
    for mode in MODES[1:]:
        assert all_results[mode]==baseline, f"Result mismatch for {mode}"
    assert baseline["inactive_author"]["total_count"]==0 and baseline["no_match"]["total_count"]==0
    assert not baseline["empty_page"]["posts"] and baseline["empty_page"]["total_count"]>0
    assert baseline["own_drafts"]["total_count"]>0
    assert all(r["author_id"]==1 and r["status"]=="draft" for r in baseline["own_drafts"]["posts"])
    for name in ("geo_bbox","auth_geo_bbox","antimeridian","rare_tag","multi_tag_casefold","rare_text","literal_wildcards","polygon","radius","deep_offset"):
        assert baseline[name]["total_count"]>0, f"Fixture did not exercise {name}"
    # Independent reference COUNT predicates, not the optional FILTER, catch visibility/count
    # mistakes that would otherwise give equivalent (but equally wrong) results in every plan.
    expected=json.loads(pg.sql("""SELECT jsonb_build_object(
        'anon_feed',(SELECT count(*) FROM instamaps_v3.posts p JOIN instamaps_v3.users u ON u.id=p.author_id WHERE u.is_active AND p.status='published'),
        'own_profile',(SELECT count(*) FROM instamaps_v3.posts p WHERE p.author_id=1),
        'own_drafts',(SELECT count(*) FROM instamaps_v3.posts p WHERE p.author_id=1 AND p.status='draft'),
        'other_profile',(SELECT count(*) FROM instamaps_v3.posts p WHERE p.author_id=2 AND p.status='published'));"""))
    for name,total in expected.items():
        assert baseline[name]["total_count"]==total,(name,total,baseline[name]["total_count"])
    assert baseline["anon_feed"]["total_count"]==baseline["auth_feed"]["total_count"]
    assert [r["id"] for r in baseline["anon_feed"]["posts"]]==[r["id"] for r in baseline["auth_feed"]["posts"]]
    assert any(r["liked_by_me"] or r["bookmarked_by_me"] for r in baseline["auth_feed"]["posts"]), "No personalized fixture coverage"
    for name in ("geo_bbox","auth_geo_bbox","polygon"):
        for row in baseline[name]["posts"]:
            lon,lat=row["location"]["coordinates"]
            assert 7.426-1e-8<=lon<=7.432+1e-8 and 43.736-1e-8<=lat<=43.742+1e-8,(name,lon,lat)
    for row in baseline["antimeridian"]["posts"]:
        lon,lat=row["location"]["coordinates"]
        assert (lon>=179 or lon<=-179) and -10<=lat<=10
    for name,expected_tags in (("rare_tag",{"raretag"}),("multi_tag_casefold",{"forest","nature"})):
        assert all(expected_tags<={tag.lower() for tag in r["tags"]} for r in baseline[name]["posts"])
    assert all("50%_!" in r["title"] for r in baseline["literal_wildcards"]["posts"])
    return {name:{"total_count":r["total_count"],"total_pages":r["total_pages"],
                  "returned":len(r["posts"]),
                  "sha256":hashlib.sha256(json.dumps(r,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()}
            for name,r in baseline.items()}


COUNTERS=("SELECT jsonb_object_agg(name,jsonb_build_object('generic',generic_plans,'custom',custom_plans))"
          " FROM pg_prepared_statements WHERE name IN ('feed_count','feed_page');\n")
EXPLAIN="EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON, TIMING OFF, SUMMARY ON) "


def node_summary(node):
    nodes=[node]
    for child in node.get("Plans",[]):
        nodes+=node_summary(child)
    return nodes


def parse_plan(raw):
    obj=json.loads(raw)[0]
    root=obj["Plan"]
    nodes=node_summary(root)
    return {
        "planning_ms":obj.get("Planning Time",0.0),
        "execution_ms":obj["Execution Time"],
        "shared_hit_blocks":root.get("Shared Hit Blocks",0),
        "shared_read_blocks":root.get("Shared Read Blocks",0),
        "temp_read_blocks":root.get("Temp Read Blocks",0),
        "temp_written_blocks":root.get("Temp Written Blocks",0),
        "indexes":sorted({v["Index Name"] for v in nodes if "Index Name" in v}),
        "relations_seq_scanned":sorted({v.get("Relation Name","?") for v in nodes if v["Node Type"]=="Seq Scan"}),
        "rows_removed_by_filter":sum(v.get("Rows Removed by Filter",0)*v.get("Actual Loops",1) for v in nodes),
        "plan":obj,
    }


def delta(before,after):
    result={}
    for query in ("feed_count","feed_page"):
        changes={k:after[query][k]-before[query][k] for k in ("generic","custom")}
        assert sum(changes.values())==1,(query,changes)
        result[query]="generic" if changes["generic"] else "custom"
    return result


def benchmark_session(pg,count,page,mode,cases,order,phase,repeats,train):
    script=prepare(count,page,mode)
    if train:
        script+="\\o /dev/null\n"
        # Broad-first mixed workload on one prepared statement as in a reused SQLx connection.
        for name in ("anon_feed","anon_feed","auth_feed","anon_feed","own_profile","anon_feed",
                     "geo_bbox","auth_feed","rare_tag","anon_feed","rare_text","anon_feed"):
            args=cases[name]
            script+=execute("feed_count",args)+";\n"+execute("feed_page",args)+";\n"
        script+="\\o\n"
    script+=mark("counters/initial")+COUNTERS
    sequence=[]
    for i in range(repeats):
        shuffled=list(order)
        random.Random(17+i).shuffle(shuffled)
        for name in shuffled:
            args=cases[name]
            key=f"{name}/{i}"
            sequence.append((name,i,key))
            script+=mark(key+"/count")+EXPLAIN+execute("feed_count",args)+";\n"
            script+=mark(key+"/page")+EXPLAIN+execute("feed_page",args)+";\n"
            script+=mark(key+"/counters")+COUNTERS
    parts=sections(pg.sql(script,timeout=300))
    previous=json.loads(parts["counters/initial"])
    initial=previous
    observations=[]
    for name,iteration,key in sequence:
        current=json.loads(parts[key+"/counters"])
        row={"phase":phase,"mode":mode,"case":name,"iteration":iteration,
             "plan_kind":delta(previous,current),
             "count":parse_plan(parts[key+"/count"]),
             "page":parse_plan(parts[key+"/page"])}
        observations.append(row)
        previous=current
    return observations,{"initial":initial,"final":previous}


def server_ms(observation, query):
    p=observation[query]
    return p["planning_ms"]+p["execution_ms"]


def summarize(report):
    observations=report["observations"]
    text=["# Feed SQL prepared-plan diagnostic","",
          f"PostgreSQL {report['database']['server_version']}; PostGIS {report['database']['postgis']}; "
          f"{report['database']['posts']:,} synthetic posts; shared buffers {report['database']['shared_buffers']}.",
          "",
          "All result counts, ordered post JSON and personalized fields are exactly equal across plan modes; privacy checks passed.",
          "",
          "Warm results: median server planning + execution time for count and page combined (ms). "
          "Does not include API/Redis/network latency or the prospective SET LOCAL round trip.",
          "",
          "| Case | auto p50 | forced generic p50 | forced custom p50 | auto → custom | auto generic count/page uses |",
          "|---|---:|---:|---:|---:|---|"]
    warm={}
    for case in report["warm_cases"]:
        vals={}
        breakdown={}
        kinds=[]
        for mode in MODES:
            items=[o for o in observations if o["phase"]=="warm" and o["case"]==case and o["mode"]==mode]
            vals[mode]=statistics.median(server_ms(o,"count")+server_ms(o,"page") for o in items)
            breakdown[mode]={q:statistics.median(server_ms(o,q) for o in items) for q in ("count","page")}
            if mode=="auto":
                kinds=[sum(o["plan_kind"][query]=="generic" for o in items) for query in ("feed_count","feed_page")]
        improvement=100*(vals["auto"]-vals["force_custom_plan"])/max(vals["auto"],1e-6)
        text.append(f"| {case} | {vals['auto']:.3f} | {vals['force_generic_plan']:.3f} | {vals['force_custom_plan']:.3f} | {improvement:+.1f}% | {kinds[0]}/{kinds[1]} |")
        warm[case]={"median_ms":vals,"median_breakdown_ms":breakdown,"improvement_pct":improvement,"auto_generic_uses":kinds}
    text+=["","Warm workload decomposition (separate median planning + execution times):",
           "", "| Case | auto count/page ms | forced custom count/page ms |", "|---|---|---|"]
    for case,data in warm.items():
        a=data["median_breakdown_ms"]["auto"];c=data["median_breakdown_ms"]["force_custom_plan"]
        text.append(f"| {case} | {a['count']:.3f}/{a['page']:.3f} | {c['count']:.3f}/{c['page']:.3f} |")
    text+=["","Cold phase (if enabled): each forced plan mode starts after restart of the private PostgreSQL process, "
           "so shared buffers and prepared statements are empty. OS/kernel cache remains uncontrolled. "
           "A count is followed by the page, as in production; do not call the page independent disk-cold.",
           "", "| Case/mode | server count+page (ms) | shared reads count/page |", "|---|---:|---|"]
    for o in observations:
        if o["phase"]=="cold-shared-buffers":
            text.append(f"| {o['case']} / {o['mode']} | {server_ms(o,'count')+server_ms(o,'page'):.3f} | {o['count']['shared_read_blocks']}/{o['page']['shared_read_blocks']} |")
    text+=["","Decision: **diagnostic only**. Never select a runtime change from forced-generic stress alone. "
           "A scoped custom-plan candidate requires that actual auto selects generic plans on the affected case, "
           "repeatable material improvement with planning cost included, and API-level validation including the extra round trip. "
           "Broad feed behavior, exact pagination, visibility, and transactional cache invalidation remain unchanged."]
    return "\n".join(text)+"\n",warm


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root",type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument("--posts",type=int,default=60000)
    parser.add_argument("--repeats",type=int,default=5)
    parser.add_argument("--output",type=Path,default=Path("tests/query-benchmark-results"))
    parser.add_argument("--skip-cold-restarts",action="store_true",help="omit private PostgreSQL process restarts")
    args=parser.parse_args()
    if not 10000<=args.posts<=250000 or not 3<=args.repeats<=12:
        parser.error("bounded fixture: 10000–250000 posts, 3–12 repeats")
    root=args.repo_root.resolve()
    assert IMAGE in (root/"docker-compose.yml").read_text(), "PostGIS image changed: review benchmark image before running"
    count,page=extract_sql(root)
    migrations=sorted((root/"backend/rust-api/migrations").glob("*.sql"))
    assert [p.name[:4] for p in migrations]==[f"{i:04d}" for i in range(1,len(migrations)+1)], "Unexpected migration sequence"
    pg=IsolatedPostgres()
    try:
        pg.start()
        for migration in migrations:
            pg.sql(migration.read_text(),timeout=60)
        pg.sql(fixture_sql(args.posts),timeout=300)
        database=json.loads(pg.sql("""SELECT jsonb_build_object(
            'server_version',current_setting('server_version'),'postgis',postgis_lib_version(),
            'shared_buffers',current_setting('shared_buffers'),'work_mem',current_setting('work_mem'),
            'effective_cache_size',current_setting('effective_cache_size'),'jit',current_setting('jit'),
            'posts',(SELECT count(*) FROM instamaps_v3.posts),
            'published',(SELECT count(*) FROM instamaps_v3.posts WHERE status='published'),
            'users',(SELECT count(*) FROM instamaps_v3.users),
            'media',(SELECT count(*) FROM instamaps_v3.media),
            'likes',(SELECT count(*) FROM instamaps_v3.likes),
            'comments',(SELECT count(*) FROM instamaps_v3.comments),
            'posts_total_bytes',pg_total_relation_size('instamaps_v3.posts'));"""))
        assert database["posts"]==args.posts,"Fixture count mismatch"
        cases=scenarios(args.posts)
        equivalent=checked_results(pg,count,page,cases)
        warm_cases=["anon_feed","auth_feed","own_profile","geo_bbox","auth_geo_bbox","rare_tag","rare_text","deep_offset"]
        report={"database":database,"fixture":"deterministic synthetic input; no real user data",
                "image":IMAGE,"container_resources":{"cpus":2,"memory":"2g","shm":"256m"},
                "read_sql_sha256":hashlib.sha256((count+"\n"+page).encode()).hexdigest(),
                "migration_sha256":{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in migrations},
                "exact_count_sql":count,"exact_page_sql":page,"equivalent_results":equivalent,
                "warm_cases":warm_cases,"warm_repeats":args.repeats,"observations":[],"warm_counters":{}}
        for mode in MODES:
            rows,counters=benchmark_session(pg,count,page,mode,cases,warm_cases,"warm",args.repeats,True)
            report["observations"]+=rows;report["warm_counters"][mode]=counters
        if not args.skip_cold_restarts:
            # Forced generic stress and forced custom first request after a full database-process restart.
            # Actual auto first request is custom; warm auto selection is measured separately.
            for case in ("anon_feed","geo_bbox","rare_tag"):
                for mode in ("force_generic_plan","force_custom_plan"):
                    pg.restart()
                    rows,_=benchmark_session(pg,count,page,mode,cases,[case],"cold-shared-buffers",1,False)
                    report["observations"]+=rows
        summary,warm=summarize(report)
        report["warm_summary"]=warm
        args.output.mkdir(parents=True,exist_ok=True)
        (args.output/"report.json").write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
        (args.output/"summary.md").write_text(summary)
        print(summary)
    finally:
        pg.close()


if __name__=="__main__":
    main()
