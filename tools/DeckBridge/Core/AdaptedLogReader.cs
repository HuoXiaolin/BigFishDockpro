// Adapted from BrimDeck (Apache-2.0), pinned 5cbf5596.
// BigFishDockpro changes: bounded metadata projection replaces whole-line DOM parsing.
using System.Text.Json;

namespace BrimDeck.Core;

public sealed class LogReader
{
    // Session logs only grow at the end. Each file remembers where its last complete line ended, together with the
    // Codex parser's running state, so a refresh parses only the lines written since. A shorter or rewritten file,
    // or an earlier start date, is parsed again from the beginning; a later start date drops the entries before it.
    private sealed class CacheItem(DateTimeOffset cutoff)
    {
        public DateTimeOffset Cutoff = cutoff;
        public long Length, Offset;
        public DateTime Modified, Created;
        public readonly List<TokenEntry> Entries = [];
        public JsonElement Quota;
        public DateTimeOffset? QuotaTime;
        public JsonElement DayStartQuota;
        public DateTimeOffset? DayStartTime;
        public int Errors;
        public CodexAccounting? Codex;
    }
    // Claude and Codex read different folders; each keeps only the files its latest read visited.
    private readonly Dictionary<ProviderId, Dictionary<string, CacheItem>> _caches = [];
    // The merged entries of the latest read, kept while no file changed and the start date stayed: most refreshes find nothing new.
    private readonly Dictionary<ProviderId, (DateTimeOffset Cutoff, List<TokenEntry> Entries)> _merged = [];
    // A line longer than this (a huge tool result) is skipped and counted as unreadable instead of growing the buffer without end.
    public const int DefaultMaxLine = 256 << 10;
    private readonly int _maxLine;
    // Throttle only an oversized local scan. The independent account request
    // continues every refresh and must never write live credentials into this cache.
    private sealed record ScanPause(DateTimeOffset Until, DateTime? Start, string[] Roots, DateTimeOffset? At, JsonElement LocalQuota);
    private ScanPause? _codexPause;
    CodexLedger? _ledger;
    int _files;
    long _bytes;
    static long PeakWorkingSet()
    {
        using var process = System.Diagnostics.Process.GetCurrentProcess();
        return process.PeakWorkingSet64;
    }
    static void Diagnostics(ProviderSnapshot result, int files, long bytes, long start, string stage)
    {
        result.Details["scan"] = JsonSerializer.Serialize(new {files, bytes, stage,
            elapsedMs=Environment.TickCount64-start, heapLimit=GC.GetGCMemoryInfo().TotalAvailableMemoryBytes,
            peakWorkingSet=bytes!=0 || stage!="complete" ? PeakWorkingSet() : (long?)null });
    }

    public LogReader(int maxLine = DefaultMaxLine) => _maxLine = Math.Max(1024, maxLine);

    public ProviderSnapshot Read(ProviderId id, string root, DateTimeOffset now, DateTime? startDate = null) => Read(id, [root], now, startDate);

    // roots are data folders of the same tool; place names where they are, for the note shown with the statistics.
    public ProviderSnapshot Read(ProviderId id, IReadOnlyList<string> roots, DateTimeOffset now, DateTime? startDate = null, string? place = null)
    {
        // The account request is made after local accounting. A partial log read
        // must neither cancel that request nor publish a misleading local total.
        if (id != ProviderId.Codex) return ReadSessions(id, roots, now, startDate, place);
        var start = Environment.TickCount64;
        _files = 0; _bytes = 0;
        if (_codexPause is { } pause)
        {
            if (now < pause.Until && startDate == pause.Start && roots.SequenceEqual(pause.Roots, StringComparer.OrdinalIgnoreCase))
                return QuotaOnly(pause.LocalQuota, pause.At, true);
            _codexPause = null;
        }
        try
        {
            var result = ReadSessions(id, roots, now, startDate, place);
            Diagnostics(result,_files,_bytes,start,result.UsageComplete ? "complete" : "partial");
            return result;
        }
        catch (Exception ex) when (id == ProviderId.Codex &&
            ex is OutOfMemoryException or IOException or UnauthorizedAccessException or JsonException or FormatException or OverflowException or ArgumentException or InvalidOperationException)
        {
            _merged.Remove(id);
            _ledger=null;
            DateTimeOffset? at = null;
            JsonElement latest = default;
            if (_caches.Remove(id, out var failed))
            {
                foreach (var item in failed.Values)
                    if (item.QuotaTime is { } time && time <= now && (at == null || time > at))
                    { at = time; latest = item.Quota; }
                failed.Clear();
            }
            bool oversized = ex is OutOfMemoryException;
            if (oversized) _codexPause = new(now.AddMinutes(5), startDate, [.. roots], at, latest);
            var result = QuotaOnly(latest, at, oversized);
            Diagnostics(result,_files,_bytes,start,oversized ? "scan-budget" : "scan-error");
            return result;
        }
    }

    static ProviderSnapshot QuotaOnly(JsonElement latest, DateTimeOffset? at, bool oversized)
    {
        var result = new ProviderSnapshot(ProviderId.Codex)
        {
            UsageComplete = false, QuotaTime = at,
            UsageNote = oversized ? "本机会话超过内存预算" : "本机会话读取失败"
        };
        if (at.HasValue) ApplyLocalQuota(result, latest, at.Value);
        return result;
    }

    static void ApplyLocalQuota(ProviderSnapshot result, JsonElement latest, DateTimeOffset at)
    {
        result.Quotas = QuotaParser.Codex(latest, at, false);
        result.Plan = latest.Get("plan_type").Text();
        result.Source = Loc.T("本地配额快照", "Local quota snapshot");
        result.Status = Loc.T("本地记录", "Local records");
    }

    private ProviderSnapshot ReadSessions(ProviderId id, IReadOnlyList<string> roots, DateTimeOffset now, DateTime? startDate, string? place)
    {
        var result = new ProviderSnapshot(id);
        var cutoff = new DateTimeOffset(startDate?.Date ?? now.LocalDateTime.Date.AddDays(-29));
        result.UsageStart = cutoff.LocalDateTime.Date;
        var folders = id == ProviderId.Pi ? new[] { "" } : id == ProviderId.Codex ? new[] { "sessions", "archived_sessions" } : new[] { "projects" };
        if (!_caches.TryGetValue(id, out var cache)) _caches[id] = cache = new(StringComparer.OrdinalIgnoreCase);
        var visited = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        bool changed = !_merged.TryGetValue(id, out var merged) || merged.Cutoff != cutoff;
        if (changed)
        {
            // A wider date range reparses each file. Do not pin the superseded
            // entries until the complete replacement history has been built.
            _merged.Remove(id);
            merged = default;
        }
        bool prune = changed;
        if (id==ProviderId.Codex && (cache.Count==0 || cache.Values.Any(c=>cutoff<c.Cutoff)))
        {
            cache.Clear();
            _ledger=new CodexLedger();
        }
        int count = 0, errors = 0;
        JsonElement latestQuota = default;
        DateTime today = now.LocalDateTime.Date;
        CacheItem? firstToday = null;
        (DateTimeOffset At, long Output, double Ms)? lastTurn = null;
        var options = new EnumerationOptions { RecurseSubdirectories = true, IgnoreInaccessible = true, AttributesToSkip = FileAttributes.ReparsePoint };
        foreach (var folder in roots.SelectMany(dataRoot => folders.Select(name => Path.Combine(dataRoot, name))))
        {
            if (!Directory.Exists(folder)) continue;
            result.UsageAvailable = true;
            // The enumeration already carries each file's size and time, so no file is asked for them again.
            foreach (var info in new DirectoryInfo(folder).EnumerateFiles("*.jsonl", options))
            {
                string file = info.FullName;
                try
                {
                    if (info.LastWriteTimeUtc < cutoff.UtcDateTime) continue;
                    visited.Add(file);
                    if (!cache.TryGetValue(file, out var cached) || cutoff < cached.Cutoff || info.CreationTimeUtc != cached.Created || info.Length < cached.Length ||
                        info.Length == cached.Length && info.LastWriteTimeUtc != cached.Modified)
                    {
                        prune |= cached!=null;
                        cache[file] = cached = new CacheItem(cutoff) { Created=info.CreationTimeUtc };
                    }
                    else if (cached.Cutoff < cutoff)
                    {
                        cached.Entries.RemoveAll(entry => entry.Time < cutoff); cached.Codex?.Reindex();
                        cached.Cutoff = cutoff;
                    }
                    if (cached.DayStartTime is { } old && old.LocalDateTime.Date != today)
                    { cached.DayStartTime = null; cached.DayStartQuota = default; }
                    if (info.Length != cached.Length || info.LastWriteTimeUtc != cached.Modified)
                    {
                        long before = cached.Offset;
                        Parse(file, id, cached, info, today, now);
                        if (id == ProviderId.Codex) _bytes+=cached.Offset-before;
                        changed = true;
                    }
                    count++; errors += cached.Errors;
                    if (cached.Codex?.LastTurn is { } completed && completed.At >= cutoff && completed.At <= now &&
                        (lastTurn is null || completed.At > lastTurn.Value.At)) lastTurn = completed;
                    if (id==ProviderId.Codex) _files=count;
                    if (cached.DayStartTime is { } first && (firstToday is null || first < firstToday.DayStartTime)) firstToday = cached;
                    if (cached.QuotaTime is { } time && (result.QuotaTime is null || time > result.QuotaTime))
                    { result.QuotaTime = time; latestQuota = cached.Quota; }
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { errors++; prune = changed = true; cache.Remove(file); }
            }
        }
        foreach (var gone in cache.Keys.Where(file => !visited.Contains(file)).ToList()) { cache.Remove(gone); prune = changed = true; }
        if (changed && id == ProviderId.Codex)
        {
            if (prune) _ledger!.Prune(cache.Values.Where(c=>c.Codex!=null).Select(c=>c.Codex!.Owner).ToHashSet(),cutoff);
            _merged[id] = merged = (cutoff, _ledger!.Snapshot());
        }
        else if (changed)
        {
            // Pre-size once: repeated dictionary growth temporarily keeps both
            // bucket arrays, which can exhaust the helper's fixed heap budget.
            var entries = new Dictionary<string, TokenEntry>(cache.Values.Sum(file => file.Entries.Count));
            foreach (var cached in cache.Values)
                foreach (var entry in cached.Entries)
                {
                    if (entry.Time < cutoff || entry.Time > now || entry.Total <= 0) continue;
                    // Streaming Claude records can repeat an id across files; keep its most complete usage.
                    if (!entries.TryGetValue(entry.Key, out var old) || entry.Total >= old.Total) entries[entry.Key] = entry;
                }
            var ordered = entries.Values.ToList();
            ordered.Sort((a, b) => a.Time.CompareTo(b.Time));
            _merged[id] = merged = (cutoff, ordered);
        }
        result.Entries = merged.Entries!;
        var where = place ?? Loc.T("本机", "This PC");
        result.UsageNote = result.UsageAvailable ? Loc.T($"{where} {cutoff.LocalDateTime:yyyy-MM-dd} 起 · {count} 个记录文件", $"{where} since {cutoff.LocalDateTime:yyyy-MM-dd} · " + Loc.Count(count, "record file", "record files"))
            : Loc.T("未找到本机会话记录。", "No local session records were found.");
        result.UsageComplete = errors == 0;
        if (errors > 0) result.UsageNote += Loc.T($" · {errors} 处记录未能读取", " · " + Loc.Count(errors, "record", "records") + " could not be read");
        if (result.QuotaTime is { } latestAt) ApplyLocalQuota(result, latestQuota, latestAt);
        if (lastTurn is { Output: > 0, Ms: > 0 } speed && double.IsFinite(speed.Ms))
            result.Details["codexSpeed"] = JsonSerializer.Serialize(new { at = speed.At, output = speed.Output, elapsedMs = speed.Ms });
        if (firstToday?.DayStartTime is { } firstAt)
        {
            var metrics = QuotaParser.Codex(firstToday.DayStartQuota, firstAt, false);
            result.Details["quotaDayStart"] = JsonSerializer.Serialize(new { at = firstAt,
                plan = firstToday.DayStartQuota.Get("plan_type").Text(),
                quotas = metrics.Select(q => new { label = q.Label, window = q.Minutes, percent = q.UsedPercent, reset = q.ResetAt }) });
        }
        return result;
    }

    // BigFishDockpro adaptation: skip non-accounting values while streaming.
    // A multi-megabyte tool result never becomes a large buffer or JSON DOM.
    private void Parse(string file, ProviderId id, CacheItem item, FileInfo info, DateTime today, DateTimeOffset now)
    {
        using var stream = SharedFile.Open(file);
        stream.Seek(item.Offset, SeekOrigin.Begin);
        var lines = new AccountingJsonLines(stream, Math.Min(_maxLine, 256 * 1024));
        while (lines.Position < info.Length && lines.Next(out var json, out var invalid))
        {
            if (invalid) item.Errors++;
            else if (!json.IsEmpty) ParseLine(json, id, item, today, now);
            item.Offset = lines.Position;
        }
        item.Length = info.Length; item.Modified = info.LastWriteTimeUtc;
    }

    // ParseLine reads only lines with one of these keys.
    private static readonly byte[][] UsageKeys = ["\"rate_limits\""u8.ToArray(), "\"token_count\""u8.ToArray(), "\"turn_context\""u8.ToArray(), "\"usage\""u8.ToArray(),
        "\"thread_settings_applied\""u8.ToArray(), "\"session_meta\""u8.ToArray(), "\"task_started\""u8.ToArray(), "\"task_complete\""u8.ToArray()];
    private static readonly int KeyTail = UsageKeys.Max(key => key.Length) - 1;
    private static bool HasUsageKey(ReadOnlySpan<byte> span)
    {
        foreach (var key in UsageKeys) if (span.IndexOf(key) >= 0) return true;
        return false;
    }

    // Pi records disjoint token categories. Read only accounting metadata, never message content or auth files.
    // Entry ids and timestamps survive forks/clones, so copied history is counted once across session files.
    private static void ParsePi(JsonElement obj, DateTimeOffset? time, CacheItem item)
    {
        var type = obj.Get("type").Text();
        var message = obj.Get("message");
        var source = type == "message" ? message : obj;
        if (type == "message" && message.Get("role").Text() != "assistant") return;
        if (type is not ("message" or "usage" or "compaction" or "branch_summary")) return;
        if (message.Get("stopReason").Text() == "pending") return;
        time = source.Get("timestamp").Date() ?? time;
        if (time is null || time < item.Cutoff) return;
        var usage = source.Get("usage");
        if (usage.ValueKind != JsonValueKind.Object) return;
        long input = usage.Get("input").Count(), read = usage.Get("cacheRead").Count();
        long write = usage.Get("cacheWrite").Count(), output = usage.Get("output").Count();
        long hour = Math.Min(write, usage.Get("cacheWrite1h").Count());
        var model = source.Get("model").Text();
        if (model.Length == 0) model = "unknown";
        var provider = source.Get("provider").Text();
        // Do not mix provider-specific recorded costs into one inferred model price.
        var modelName = string.Intern(provider.Length == 0 ? model : provider + "/" + model);
        decimal? cost = null;
        var reported = usage.Get("cost").Get("total");
        if (reported.ValueKind == JsonValueKind.Number && reported.TryGetDecimal(out var value) && value >= 0) cost = value;
        var identity = obj.Get("id").Text();
        if (identity.Length == 0) identity = usage.GetRawText();
        Add(item, new($"pi:{time:O}:{provider}:{model}:{identity}", time.Value, modelName,
            input, read, write - hour, hour, output, cost));
    }

    // Claude writes one line per content block of a message, each with the message's usage so far: a repeat of the entry just added
    // replaces it when at least as complete, so the cache holds each message once. Repeats across files are merged in Read.
    private static void Add(CacheItem item, TokenEntry entry)
    {
        if (item.Entries.Count > 0 && item.Entries[^1].Key == entry.Key) { if (entry.Total >= item.Entries[^1].Total) item.Entries[^1] = entry; }
        else item.Entries.Add(entry);
    }

    private void ParseLine(ReadOnlyMemory<byte> line, ProviderId id, CacheItem item, DateTime today, DateTimeOffset now)
    {
        if (line.Span.StartsWith((ReadOnlySpan<byte>)[0xEF, 0xBB, 0xBF])) line = line[3..]; // UTF-8 byte order mark
        if (!HasUsageKey(line.Span)) return;
        try
        {
            using var doc = JsonDocument.Parse(line);
            var obj = doc.RootElement;
            var time = obj.Get("timestamp").Date();
            var type = obj.Get("type").Text();
            if (id == ProviderId.Pi)
            {
                ParsePi(obj, time, item);
            }
            else if (id == ProviderId.Codex)
            {
                var payload = obj.Get("payload");
                var limits = payload.Get("rate_limits");
                // Account-only events can have no token counters. A later empty
                // window must not erase a valid percentage (including real 0%).
                if (time is { } observed && limits.ValueKind == JsonValueKind.Object && (limits.Get("limit_id").Text() is "" or "codex") &&
                    (limits.Get("primary").Get("used_percent").Number() is >= 0 and <= 100 ||
                     limits.Get("secondary").Get("used_percent").Number() is >= 0 and <= 100))
                {
                    if (item.QuotaTime is null || observed >= item.QuotaTime)
                    { item.Quota = limits.Clone(); item.QuotaTime = observed; }
                    if (observed.LocalDateTime.Date == today && (item.DayStartTime is null || observed < item.DayStartTime))
                    { item.DayStartQuota = item.QuotaTime == observed ? item.Quota : limits.Clone(); item.DayStartTime = observed; }
                }
                if (time > now && time > DateTimeOffset.UtcNow) return;
                item.Codex ??= new CodexAccounting(_ledger!);
                if (!item.Codex.Read(obj, time, item.Cutoff)) item.Errors++;
            }
            else
            {
                if (type != "assistant" || time is null || time < item.Cutoff) return;
                var message = obj.Get("message");
                var usage = message.Get("usage");
                if (usage.ValueKind != JsonValueKind.Object) return;
                var creation = usage.Get("cache_creation_input_tokens").Count();
                var hour = Math.Min(creation, usage.Get("cache_creation").Get("ephemeral_1h_input_tokens").Count());
                var key = message.Get("id").Text();
                if (key.Length == 0) key = obj.Get("uuid").Text();
                if (key.Length == 0) key = $"{time:O}:{usage.GetRawText()}";
                Add(item, new("claude:" + key, time.Value, string.Intern(message.Get("model").Text()), usage.Get("input_tokens").Count(),
                    usage.Get("cache_read_input_tokens").Count(), creation - hour, hour, usage.Get("output_tokens").Count()));
            }
        }
        catch (JsonException) { item.Errors++; }
        catch (Exception ex) when (id == ProviderId.Codex && ex is InvalidOperationException or FormatException or OverflowException)
        { item.Errors++; }
    }
}

public static class QuotaParser
{
    public static List<Quota> Codex(JsonElement root, DateTimeOffset now, bool online)
    {
        var limits = online ? root.Get("rate_limit") : root;
        var result = new List<Quota>();
        foreach (var field in online ? new[] { "primary_window", "secondary_window" } : new[] { "primary", "secondary" })
        {
            var window = limits.Get(field);
            if (window.Get("used_percent").Number() is not { } used || used is not (>= 0 and <= 100)) continue;
            int? minutes = online ? (window.Get("limit_window_seconds").Number() is { } seconds ? (int)(seconds / 60) : null) :
                (window.Get("window_minutes").Number() is { } mins ? (int)mins : null);
            var reset = window.Get(online ? "reset_at" : "resets_at").Date();
            if (reset is null && window.Get("reset_after_seconds").Number() is { } after && after is >= 0 and < 31536000) reset = now.AddSeconds(after);
            string label = minutes switch
            {
                60 => "每小时额度",
                1440 => "每日额度",
                10080 => "每周额度",
                int duration when duration > 0 && duration % 1440 == 0 => $"{duration / 1440} 天额度",
                int duration when duration > 0 && duration % 60 == 0 => $"{duration / 60} 小时额度",
                > 0 => $"{minutes} 分钟额度",
                _ => field.StartsWith("primary") ? "主要额度" : "次要额度"
            };
            result.Add(new(label, Math.Clamp(used, 0, 100), reset, minutes));
        }
        return result;
    }
    public static List<Quota> Claude(JsonElement root)
    {
        var result = new List<Quota>();
        void Add(string label, double? percent, DateTimeOffset? reset, int? window)
        {
            if (percent is not { } value || value < 0 || result.Any(q => q.Label == label)) return;
            result.Add(new(label, value, reset, window));
        }
        foreach (var (key, label, window) in new[] { ("five_hour", "5 小时额度", 300), ("seven_day", "每周额度", 10080) })
            Add(label, root.Get(key).Get("utilization").Number(), root.Get(key).Get("resets_at").Date(), window);
        // Current Claude clients read server-driven limits, including Fable, from scope.model.display_name.
        // The server decides entitlement; missing/null meters never become an invented zero for a plan.
        foreach (var limit in root.Get("limits").Items())
        {
            string kind = limit.Get("kind").Text(), group = limit.Get("group").Text();
            string model = limit.Get("scope").Get("model").Get("display_name").Text();
            string surface = limit.Get("scope").Get("surface").Get("display_name").Text();
            if (kind == "session") Add("5 小时额度", limit.Get("percent").Number(), limit.Get("resets_at").Date(), 300);
            else if (kind == "weekly_all") Add("每周额度", limit.Get("percent").Number(), limit.Get("resets_at").Date(), 10080);
            else if (!string.IsNullOrWhiteSpace(model.Length > 0 ? model : surface))
            {
                var name = model.Length > 0 ? model : surface;
                bool weekly = group == "weekly" || kind == "weekly_scoped";
                Add(name + (weekly ? " 每周" : ""), limit.Get("percent").Number(), limit.Get("resets_at").Date(), weekly ? 10080 : null);
            }
        }
        foreach (var (key, name) in new[] { ("seven_day_opus", "Opus"), ("seven_day_sonnet", "Sonnet") })
            if (!result.Any(q => q.Label.StartsWith(name, StringComparison.OrdinalIgnoreCase)))
                Add(name + " 每周", root.Get(key).Get("utilization").Number(), root.Get(key).Get("resets_at").Date(), 10080);
        return result;
    }
    public static List<Quota> Cursor(JsonElement root)
    {
        var plan = root.Get("planUsage");
        if (plan.ValueKind != JsonValueKind.Object) plan = root.Get("individualUsage").Get("plan");
        var reset = root.Get("billingCycleEnd").Date();
        var result = new List<Quota>();
        foreach (var (key, label) in new[] { ("autoPercentUsed", "Cursor 模型"), ("apiPercentUsed", "其他模型") })
            if (plan.Get(key).Number() is { } percent) result.Add(new(label, Math.Clamp(percent, 0, 100), reset));
        if (result.Count == 0 && plan.Get("totalPercentUsed").Number() is { } total) result.Add(new("账期额度", Math.Clamp(total, 0, 100), reset));
        return result;
    }
    // GetSandUsageStatus reports one weekly figure for the Grok Bot / Cursor account: how much of the included
    // allowance is used (0-100) and when it resets. usagePercent shares the same scale as the Cursor quotas above.
    public static Quota? SandUsage(JsonElement root)
    {
        if (root.Get("usagePercent").Number() is not { } percent) return null;
        return new("Grok Bot", Math.Clamp(percent, 0, 100), root.Get("nextResetTimestampUtc").Date());
    }
    public static List<Quota> Antigravity(JsonElement root)
    {
        var result = new List<Quota>();
        var groups = root.Get("response").Get("groups");
        if (groups.ValueKind != JsonValueKind.Array) groups = root.Get("groups");
        foreach (var group in groups.Items())
            foreach (var bucket in group.Get("buckets").Items())
                if (bucket.Get("remainingFraction").Number() is { } fraction)
                {
                    var id = bucket.Get("bucketId").Text();
                    var label = id switch { "gemini-5h" => "Gemini · 5 小时", "gemini-weekly" => "Gemini · 每周", "3p-5h" => "Claude · 5 小时", "3p-weekly" => "Claude · 每周", _ => id };
                    int? minutes = id switch { "gemini-5h" or "3p-5h" => 300, "gemini-weekly" or "3p-weekly" => 10080, _ => null };
                    result.Add(new(label, (1 - Math.Clamp(fraction, 0, 1)) * 100, bucket.Get("resetTime").Date(), minutes));
                }
        if (result.Count > 0) return result;
        var configs = root.Get("userStatus").Get("cascadeModelConfigData").Get("clientModelConfigs");
        foreach (var model in configs.Items())
            if (model.Get("quotaInfo").Get("remainingFraction").Number() is { } fraction)
                result.Add(new(model.Get("label").Text(), (1 - Math.Clamp(fraction, 0, 1)) * 100, model.Get("quotaInfo").Get("resetTime").Date()));
        return result;
    }
}
