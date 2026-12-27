using System.IO;
using System.Text.Json;
using BrimDeck.Core;

static class CodexAccountingTests
{
    public static void Run()
    {
        string root = Path.Combine(Path.GetTempPath(), "bigfish-codex-accounting-" + Guid.NewGuid().ToString("N"));
        string sessions = Path.Combine(root, "sessions"); Directory.CreateDirectory(sessions);
        try
        {
            var at = new DateTimeOffset(2026, 11, 15, 10, 0, 0, TimeSpan.Zero);
            object Usage(long input, long read, long output, long write = 0) => new
            { input_tokens = input, cached_input_tokens = read, cache_write_input_tokens = write, output_tokens = output, reasoning_output_tokens = output / 2, total_tokens = input + output };
            string Line(int second, string type, object payload) => JsonSerializer.Serialize(new { timestamp = at.AddSeconds(second), type, payload }) + "\n";
            string Context(int second, string model) => Line(second, "turn_context", new { turn_id = "turn", model });
            string Count(int second, object total, object? last) => Line(second, "event_msg", new { type = "token_count", info = new { total_token_usage = total, last_token_usage = last } });
            string Record(int second, string id, object usage, object? total = null) => Line(second, "token_usage_record", new
            { session_id = "thread", turn_id = "turn", response_id = id, usage, thread_token_usage = total });
            ProviderSnapshot Read(LogReader? reader = null) => (reader ?? new LogReader()).Read(ProviderId.Codex, root, at.AddHours(2), at.LocalDateTime.Date);
            void Check(bool ok, string name) { if (!ok) throw new Exception("Codex accounting: " + name); }
            string file = Path.Combine(sessions, "fixture.jsonl");
            var u = Usage(100, 60, 10, 20);
            File.WriteAllText(file, Context(0, "model-a") + Record(1, "first", u, u) + Count(2, u, u) +
                Line(3, "event_msg", new { type = "thread_settings_applied", thread_settings = new { model = "model-b" } }) +
                Record(4, "second", u, Usage(200, 120, 20, 40)) + Count(5, Usage(200, 120, 20, 40), u) +
                Record(6, "compact", Usage(50, 0, 5)) + // No counter event: still a real call.
                Count(8, Usage(300, 180, 30, 60), u) + Record(7, "third", u, Usage(350, 180, 35, 60)) +
                Record(9, "second", u, Usage(200, 120, 20, 40)) + Record(10, "first", u, u));
            var s = Read();
            Check(s.UsageComplete && s.Entries.Count == 4, "one response, one record, both event orders and compaction");
            Check(s.Entries.Sum(e => e.Total) == 385 && s.Entries.Sum(e => e.Input) == 110 && s.Entries.Sum(e => e.CacheWrite) == 60, "cache writes disjoint; reasoning included once");
            Check(s.Entries.Single(e => e.Time == at.AddSeconds(1)).Model == "model-a" && s.Entries.Count(e => e.Model == "model-b") == 3, "in-turn model switch");
            Check(s.Entries.Any(e => e.Time == at.AddSeconds(7)), "canonical completion time replaces checkpoint time");
            File.Copy(file, Path.Combine(sessions, "fork.jsonl"));
            Check(Read().Entries.Count == 4, "copied response history deduplicated across files");
            File.Delete(Path.Combine(sessions, "fork.jsonl"));

            File.WriteAllText(file, Context(0, "legacy") + Count(1, u, u) + Count(2, u, u) +
                Count(3, Usage(200, 120, 20, 40), null) + Count(4, Usage(10, 0, 1), Usage(10, 0, 1)) +
                Count(5, Usage(9000, 0, 100), Usage(0, 0, 0)));
            s = Read();
            Check(s.UsageComplete && s.Entries.Count == 3 && s.Entries.Sum(e => e.Total) == 231, "legacy delta, reset, duplicate checkpoint, zero-usage fork snapshot");

            File.WriteAllText(file, Line(0, "session_meta", new { id = "old", model = "gpt-5.4" }) + Count(1, u, u) +
                Line(2, "event_msg", new { type = "token_count", info = new { model = "gpt-5.5", last_token_usage = u } }) +
                Record(3, "next", Usage(55, 0, 3)));
            Check(Read().Entries.Select(e => e.Model).SequenceEqual(new[] { "gpt-5.4", "gpt-5.5", "gpt-5.4" }),
                "use recorded model metadata without carrying a one-off legacy override to other calls");
            string TaggedCount(int second) => Line(second, "event_msg", new
            { type = "token_count", model = "gpt-5.4-mini", info = new { last_token_usage = u } });
            File.WriteAllText(file, Context(0, "") + TaggedCount(1) + Record(2, "r1", u) + Record(3, "r2", u) + TaggedCount(4));
            s = Read();
            Check(s.Entries.Count == 2 && s.Entries.All(e => e.Model == "gpt-5.4-mini"),
                "paired counters fill a missing response model in either order without double charging");

            using (var writer = new StreamWriter(file))
            {
                writer.Write(Context(0, "large"));
                writer.Write("{\"type\":\"response_item\",\"payload\":{\"type\":\"function_call_output\",\"output\":\"");
                string chunk = new('x', 8192);
                for (int i = 0; i < 256; i++) writer.Write(chunk);
                writer.Write("\"}}\n"); writer.Write(Record(2, "large-test", u));
            }
            s = Read(); Check(s.UsageComplete && s.Entries.Count == 1, "bounded projection skips large tool content");

            var reader = new LogReader();
            File.WriteAllText(file, Context(0, "append") + Count(2, u, u));
            Check(Read(reader).Entries.Count == 1, "legacy append baseline");
            var tail = Record(1, "append-test", u, u);
            File.AppendAllText(file, tail[..^1]);
            Check(Read(reader).Entries.Count == 1, "partial last line is retried");
            File.AppendAllText(file, "\n");
            s = Read(reader); Check(s.Entries.Count == 1 && s.Entries[0].Time == at.AddSeconds(1), "late ledger append replaces legacy entry");
            Check(Read(reader).Entries.Count == 1, "unchanged refresh stable");

            File.WriteAllText(file, Context(0, "delayed") + Record(1, "a", u, u) + Record(2, "b", Usage(200, 80, 20), Usage(300, 140, 30, 20)) +
                Count(3, u, u) + Count(4, Usage(300, 140, 30, 20), Usage(200, 80, 20)));
            s = Read(); Check(s.UsageComplete && s.Entries.Count == 2, "delayed counter paired by cumulative identity");

            File.WriteAllText(file, Context(-86401, "range") + Record(-86400, "old-day", u) + Record(1, "current-day", u));
            reader = new LogReader();
            Check(Read(reader).Entries.Count == 1, "recent range excludes previous day");
            Check(reader.Read(ProviderId.Codex, root, at.AddHours(2), at.LocalDateTime.Date.AddDays(-1)).Entries.Count == 2, "widened range reparses complete history");
            Check(Read(reader).Entries.Count == 1, "narrowed range discards older entries");
            File.AppendAllText(file, Record(3, "current-day", u));
            s = Read(reader); Check(s.UsageComplete && s.Entries.Count == 1, "response index remains valid after date range changes");

            string Quota(int second, int percent) => Line(second, "event_msg", new { type = "token_count", rate_limits = new {
                limit_id = "codex", plan_type = "plus", secondary = new { used_percent = percent, window_minutes = 10080, resets_at = at.AddDays(3).ToUnixTimeSeconds() }
            } });
            File.WriteAllText(file, Quota(-86400, 12) + Quota(8, 52));
            File.WriteAllText(Path.Combine(sessions, "other.jsonl"), Quota(7, 41) + Quota(2, 26));
            reader = new LogReader();
            s = Read(reader);
            var first = JsonSerializer.Deserialize<JsonElement>(s.Details["quotaDayStart"]);
            var metric = first.GetProperty("quotas")[0];
            Check(first.GetProperty("at").GetDateTimeOffset() == at.AddSeconds(2) && first.GetProperty("plan").GetString() == "plus" &&
                metric.GetProperty("window").GetInt32() == 10080 && metric.GetProperty("percent").GetDouble() == 26 &&
                metric.GetProperty("reset").GetDateTimeOffset() == at.AddDays(3) && s.Quotas.Single().UsedPercent == 52,
                "earliest local-day quota across files, with a separate latest reading");
            Check(!reader.Read(ProviderId.Codex, root, at.AddDays(1), at.LocalDateTime.Date).Details.ContainsKey("quotaDayStart"),
                "cached quota baseline expires at local midnight");
            File.AppendAllText(file, Line(12, "event_msg", new { type = "token_count", rate_limits = new { limit_id = "codex" } }));
            Check(Read(reader).Quotas.Single().UsedPercent == 52, "empty quota event preserves last valid snapshot");
            File.AppendAllText(file, Line(14, "event_msg", new { type = "rate_limits", rate_limits = new {
                limit_id = "codex", primary = new { used_percent = 0, window_minutes = 300 }
            } }));
            Check(Read(reader).Quotas.Single().UsedPercent == 0, "quota without a token counter accepts a real zero");
            File.AppendAllText(file, Quota(15, 111));
            Check(Read(reader).Quotas.Single().UsedPercent == 0, "invalid percentage does not wipe a valid zero");

            using (var writer = new StreamWriter(file))
            {
                writer.Write(Context(0, "large"));
                for (int j = 0; j < 4100; j++) writer.Write(Record(1, $"r{j}", u));
            }
            reader = new LogReader();
            Check(Read(reader).Entries.Count == 4100, "large response index");
            File.AppendAllText(file, Record(2, "r0", u) + Record(3, "r4099", u) + Record(4, "extra", u));
            s = Read(reader);
            Check(s.Entries.Count == 4101 && s.Entries.Count(e => e.Time == at.AddSeconds(1)) == 4100,
                "incremental replay preserves call identity and time");
            CodexLedger.StreamSnapshots = true;
            try
            {
                reader = new LogReader();
                using var prices = new Pricing(root);
                JsonElement Totals(long expected)
                {
                    var snapshot = Read(reader);
                    var ledger = CodexLedger.Stream(snapshot)!;
                    var totals = CodexTotals.Read(ledger, at.LocalDateTime.Date, prices, false);
                    var day = JsonSerializer.SerializeToElement(totals.Today);
                    Check(snapshot.UsageComplete && day.GetProperty("tokens").GetInt64() == expected &&
                        JsonSerializer.SerializeToElement(totals.Week).GetProperty("tokens").GetInt64() == expected,
                        "64-bit streaming totals and price cache");
                    return day;
                }
                File.WriteAllText(file, Context(0,"gpt-5.4") + Record(1,"big",Usage(10_000_000_000,9_000_000_000,1)));
                var fork = Path.Combine(sessions,"fork.jsonl");
                File.Copy(file,fork);
                Check(Totals(10_000_000_001).GetProperty("records").GetInt32()==1,"duplicate across files");
                File.AppendAllText(file,Record(2,"small",u));
                Totals(10_000_000_111);
                Totals(10_000_000_111);
                File.WriteAllText(file, Context(0,"gpt-5.4") + Record(3,"changed",Usage(10,1,2)));
                Totals(10_000_000_013);
                File.Delete(fork);
                Totals(12);
            }
            finally { CodexLedger.StreamSnapshots=false; }
            var timingReader = new LogReader();
            string Timed(int sec, int output) => Line(sec, "token_usage_record", new
            { turn_id = "speed", response_id = $"speed-{sec}", usage = u, turn_token_usage = new { output_tokens = output } });
            string End(int sec, string id, int wait) => Line(sec, "event_msg", new
            { type = "task_complete", turn_id = id, duration_ms = 11000, time_to_first_token_ms = wait });
            File.WriteAllText(file, Timed(1, 10) + Timed(2, 20));
            Check(!Read(timingReader).Details.ContainsKey("codexSpeed"), "unfinished turn");
            File.AppendAllText(file, End(12, "speed", 1000));
            string sample = Read(timingReader).Details["codexSpeed"];
            var speed = JsonSerializer.Deserialize<JsonElement>(sample);
            Check(speed.GetProperty("output").GetInt64() == 20 && speed.GetProperty("elapsedMs").GetDouble() == 10000 &&
                Read(timingReader).Details["codexSpeed"] == sample, "incremental speed and cached refresh");
            File.AppendAllText(file, Timed(13, 10) + End(14, "other", 1));
            Check(!Read(timingReader).Details.ContainsKey("codexSpeed"), "different turn");
            File.AppendAllText(file, End(15, "speed", 11000));
            Check(!Read(timingReader).Details.ContainsKey("codexSpeed"), "no generation time");
            CheckPricing(root, at);
        }
        finally { Directory.Delete(root, recursive: true); }
    }

    static void CheckPricing(string root, DateTimeOffset at)
    {
        var entry = new TokenEntry("codex:response:test", at, "openai/gpt-6.3-astra-2026-12-01", 100, 1000, 20, 0, 50);
        var review = entry with { Model = "codex-auto-review" };
        using var empty = new Pricing(root);
        var local = new CodexPricing(empty, true);
        var mixed = local.Summarize([entry, review, entry with { Model = "unknown" },
            entry with { Model = "gpt-5.4-preview" }, entry with { ReportedCostUsd = .1m }],
            out int builtIn, out int free);
        if (mixed != new CostSummary(.1034m, 1, 1, 2) || free != 1 || builtIn != 1 ||
            new CodexPricing(empty, false).Summarize([review], out _, out _).Unpriced != 1)
            throw new Exception("local Codex prices, reported costs, account review and unknown variants");
        var boundary = entry with { Model = "gpt-5.4", Input = 271000, CacheWrite = 0 };
        if (local.Summarize([boundary], out _, out _).Amount != .6785m ||
            local.Summarize([boundary with { Input = 271001 }], out _, out _).Amount != 1.35663m)
            throw new Exception("Codex long context includes cache, strictly above 272k");
        if (empty.ModelCount != 0 || empty.UpdatedAt != null || !empty.IsStale)
            throw new Exception("built-in prices must not delay the first online update");
        var remote = new ModelPrice("openai/gpt-6.3-astra", new(.000001m, .000003m, .0000001m, null, null), []);
        File.WriteAllText(Path.Combine(root, "model-prices.json"),
            JsonSerializer.Serialize(new { updatedAt = DateTimeOffset.UtcNow, models = new[] { remote } }));
        using var online = new Pricing(root);
        if (new CodexPricing(online, true).Summarize([entry], out builtIn, out _).Amount != .00055m ||
            builtIn != 1 || CodexPricing.MissingFrom(online).Any(m => m.Model == remote.Model))
            throw new Exception("online rates win, missing cache writes fall back without duplicate model rows");
        if (!online.TrySetManual(remote.Model, new TokenPrices(.000002m, .000004m, null, null, null), true, out _) ||
            new CodexPricing(online, true).Summarize([entry], out builtIn, out _).Amount != .00044m || builtIn != 0)
            throw new Exception("manual rate overrides online and offline prices, including cache defaults");
    }
}
