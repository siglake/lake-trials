#!/usr/bin/env python3
"""The corpus's facts, from its skeleton (skeleton.py): what README.md says of it.

    corpus_facts.py --skeleton DIR [--json FILE]

Needs duckdb.
"""
import argparse
import json

import duckdb


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--skeleton", required=True)
    parser.add_argument("--json")
    args = parser.parse_args()
    db = duckdb.connect()
    db.execute("create view t as select * from read_parquet('%s/**/*.trajectories.parquet')" % args.skeleton)
    db.execute("create view m as select * from read_parquet('%s/**/*.messages.parquet')" % args.skeleton)
    db.execute("create view c as select * from read_parquet('%s/**/*.calls.parquet')" % args.skeleton)
    facts = {}

    def take(name, sql):
        cursor = db.execute(sql)
        columns = [d[0] for d in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        facts[name] = rows
        print("== " + name)
        for row in rows:
            print("   " + "  ".join("%s=%s" % (k, v) for k, v in row.items()))

    take("trajectories", """select count(*) trajectories, count(distinct trajectory_id) distinct_ids, count(distinct instance_id) tasks,
        count(distinct repo) repositories, sum(messages) messages, sum(tools_bytes) tools_bytes from t""")
    take("by harness", "select harness, count(*) trajectories, sum(messages) messages, round(avg(messages), 1) mean_messages from t group by 1 order by 2 desc")
    take("by model", "select teacher, model, count(*) trajectories from t group by 1, 2 order by 3 desc")
    take("by reasoning effort", "select thinking, reasoning_effort, count(*) trajectories from t group by 1, 2 order by 3 desc")
    take("by task set", "select hf_dataset_name, split_part(taskset, '/', 1) taskset, count(*) trajectories from t group by 1, 2 order by 3 desc")
    take("resolved", "select resolved, count(*) as trajectories, round(100.0 * count(*) / (select count(*) from t), 2) as of_a_hundred from t group by 1 order by 1")
    take("languages", "select language, count(*) trajectories from t group by 1 order by 2 desc limit 20")
    take("categories", "select category, count(*) trajectories from t group by 1 order by 2 desc limit 12")
    take("licences of the repositories", "select license, count(*) trajectories, count(distinct repo) repositories from t group by 1 order by 2 desc")
    take("messages a trajectory", """select harness, median(messages) median, quantile_cont(messages, 0.95) p95, quantile_cont(messages, 0.99) p99, max(messages) max
        from t group by rollup(harness) order by 1 nulls first""")
    take("messages by role", """select role, count(*) messages, sum(content_bytes) content_bytes, sum(reasoning_bytes) reasoning_bytes,
        sum(arguments_bytes) arguments_bytes, sum(tool_calls) tool_calls from m group by 1 order by 2 desc""")
    take("characters a message, by role (content)", """select role, median(content_chars) median, quantile_cont(content_chars, 0.95) p95,
        quantile_cont(content_chars, 0.99) p99, max(content_chars) max from m group by 1 order by 1""")
    take("characters of reasoning an assistant message", """select median(reasoning_chars) median, quantile_cont(reasoning_chars, 0.95) p95,
        quantile_cont(reasoning_chars, 0.99) p99, max(reasoning_chars) max, sum(case when reasoning_chars > 0 then 1 else 0 end) with_reasoning, count(*) messages
        from m where role = 'assistant'""")
    take("tool calls", """select count(*) as calls, count(distinct name) as tool_names, sum(arguments_bytes) as arguments_bytes,
        median(arguments_bytes) as median_arguments, quantile_cont(arguments_bytes, 0.99) as p99_arguments, max(arguments_bytes) as max_arguments from c""")
    take("tool calls a trajectory", """with n as (select t.tid, t.harness, coalesce(sum(m.tool_calls), 0) as calls from t join m using (tid) group by 1, 2)
        select harness, median(calls) as median, quantile_cont(calls, 0.95) as p95, quantile_cont(calls, 0.99) as p99, max(calls) as max,
        sum(case when calls = 0 then 1 else 0 end) as with_none from n group by rollup(harness) order by 1 nulls first""")
    take("tools, the thirty most called", "select name, count(*) as calls, round(avg(arguments_bytes)) as mean_arguments from c group by 1 order by 2 desc limit 30")
    take("tool messages against tool calls, by harness", """select t.harness, sum(m.tool_calls) as calls,
        sum(case when m.role = 'tool' then 1 else 0 end) as tool_messages, sum(case when m.role = 'assistant' then 1 else 0 end) as assistant_messages,
        sum(case when m.role = 'user' then 1 else 0 end) as user_messages, sum(case when m.role = 'system' then 1 else 0 end) as system_messages
        from t join m using (tid) group by 1 order by 1""")
    take("bytes of text a trajectory (content, reasoning, arguments)", """with b as (select tid, sum(content_bytes + reasoning_bytes + arguments_bytes) as bytes from m group by 1)
        select median(bytes) as median, quantile_cont(bytes, 0.95) as p95, quantile_cont(bytes, 0.99) as p99, max(bytes) as max, sum(bytes) as total from b""")
    take("tool definitions a trajectory", "select median(tools) as tools, median(tools_bytes) as median_bytes, quantile_cont(tools_bytes, 0.95) as p95_bytes, max(tools_bytes) as max_bytes from t")
    take("patches", "select median(model_patch_bytes) as model_median, max(model_patch_bytes) as model_max, median(reference_patch_bytes) as reference_median, sum(case when model_patch_bytes = 0 then 1 else 0 end) as no_model_patch from t")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(facts, handle, indent=1, default=str)
            handle.write("\n")


if __name__ == "__main__":
    main()
