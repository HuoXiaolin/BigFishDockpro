// Codex's response ledger and its legacy counter events describe the same calls.
// Keep only accounting metadata; never retain prompts, tool results or credentials.
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace BrimDeck.Core;

internal sealed class CodexAccounting(CodexLedger ledger)
{
    readonly record struct Counts(long Input, long Read, long Write, long Output)
    {
        public long Total => Input + Output;
        public bool Covers(Counts old) => Input >= old.Input && Read >= old.Read && Write >= old.Write && Output >= old.Output;
        public Counts Minus(Counts old) => new(Input - old.Input, Read - old.Read, Write - old.Write, Output - old.Output);
        public bool Valid => Input >= 0 && Output >= 0 && Read >= 0 && Write >= 0 && Read + Write <= Input;
        public static Counts? Parse(JsonElement obj)
        {
            if (obj.ValueKind != JsonValueKind.Object || obj.Get("input_tokens").Number() is not { } input ||
                obj.Get("output_tokens").Number() is not { } output || input < 0 || output < 0) return null;
            var result = new Counts(obj.Get("input_tokens").Count(), obj.Get("cached_input_tokens").Count(),
                obj.Get("cache_write_input_tokens").Count(), obj.Get("output_tokens").Count());
            return result.Valid ? result : null;
        }
    }

    sealed class Observation(Guid key, string turn, Counts usage, Counts? total, bool response)
    {
        public Guid Key = key;
        public readonly string Turn = turn;
        public readonly Counts Usage = usage;
        public readonly Counts? Total = total;
        public bool Response = response, Paired;
    }

    public int Owner { get; } = ledger.NewOwner();
    readonly List<Observation> recent = [];
    readonly Dictionary<string, string> models = new(StringComparer.Ordinal);
    string model = "unknown", session = "", turn = "";
    Counts? checkpoint;
    // Only the last cumulative count is needed, even for turns with many tool calls.
    string pendingTurn = "";
    long pendingOutput;
    public (DateTimeOffset At, long Output, double Ms)? LastTurn { get; private set; }
    public void Reindex() => recent.Clear();
    static Guid Digest(string value) => new(SHA256.HashData(Encoding.UTF8.GetBytes(value)).AsSpan(0,16));
    void SetModel(string value)
    {
        if (string.IsNullOrWhiteSpace(value)) return;
        model = string.Intern(value);
        if (turn.Length == 0) return;
        if (models.Count >= 64 && !models.ContainsKey(turn)) models.Remove(models.Keys.First());
        models[turn] = model;
    }
    void Remember(Observation observation)
    {
        if (recent.Count == 32) recent.RemoveAt(0);
        recent.Add(observation);
    }
    Observation? Pair(string activeTurn, Counts usage, Counts? total, bool response)
    {
        var candidates = recent.Where(x => !x.Paired && x.Response != response && x.Turn == activeTurn && x.Usage == usage).ToArray();
        // Exact cumulative counters win. After compaction or a runtime restart,
        // the durable and live counters have different bases: pair only a unique
        // outstanding observation, never every request with identical token counts.
        var exact = total is null ? [] : candidates.Where(x => x.Total == total).ToArray();
        return exact.Length == 1 ? exact[0] : candidates.Length == 1 ? candidates[0] : null;
    }
    void Store(Guid key, DateTimeOffset time, string usedModel, Counts usage, DateTimeOffset cutoff, Observation? paired)
    {
        if (usage.Total <= 0 || time < cutoff) return;
        ledger.Store(Owner,key,new TokenEntry("",time,usedModel,usage.Input-usage.Read-usage.Write,usage.Read,usage.Write,0,usage.Output),
            paired is {Response:false} ? paired.Key : null);
    }

    // false means an accounting event existed but its counters were invalid.
    public bool Read(JsonElement obj, DateTimeOffset? at, DateTimeOffset cutoff)
    {
        string type = obj.Get("type").Text();
        var p = obj.Get("payload");
        string kind = p.Get("type").Text();
        if (type == "session_meta")
        {
            session = p.Get("session_id").Text();
            if (session.Length == 0) session = p.Get("id").Text();
            SetModel(p.Get("model").Text());
            return true;
        }
        if (type == "turn_context" || type == "event_msg" && kind == "task_started")
        {
            var id = p.Get("turn_id").Text();
            if (id.Length > 0) turn = id;
            SetModel(p.Get("model").Text());
            return true;
        }
        if (type == "event_msg" && kind == "thread_settings_applied")
        {
            SetModel(p.Get("thread_settings").Get("model").Text());
            return true;
        }
        if (at is not { } time) return true;
        if (type == "event_msg" && kind == "task_complete")
        {
            string id = p.Get("turn_id").Text();
            if (time >= cutoff && (LastTurn is null || time >= LastTurn.Value.At))
            {
                long output = id.Length > 0 && id == pendingTurn ? pendingOutput : 0;
                double ms = p.Get("duration_ms").Number() is { } duration &&
                    p.Get("time_to_first_token_ms").Number() is { } wait && wait >= 0 && duration > wait
                    ? duration - wait : 0;
                LastTurn = (time, output, ms);
            }
            if (pendingTurn == id) pendingTurn = "";
            return true;
        }
        if (type == "token_usage_record")
        {
            var response = p.Get("response_id").Text();
            if (response.Length == 0 || Counts.Parse(p.Get("usage")) is not { } usage) return false;
            string activeTurn = p.Get("turn_id").Text();
            pendingTurn = activeTurn;
            pendingOutput = p.Get("turn_token_usage").Get("output_tokens").Count();
            if (activeTurn.Length == 0) activeTurn = turn;
            string owner = p.Get("session_id").Text();
            if (owner.Length == 0) owner = session;
            var key = Digest("r:" + owner + ":" + response);
            Counts? total = Counts.Parse(p.Get("thread_token_usage"));
            var paired = Pair(activeTurn, usage, total, true);
            string usedModel = p.Get("model").Text();
            if (usedModel.Length == 0) usedModel = p.Get("usage").Get("model").Text();
            if (usedModel.Length == 0) usedModel = models.GetValueOrDefault(activeTurn, model);
            Store(key, time, usedModel, usage, cutoff, paired);
            if (paired is not null) { paired.Paired = true; paired.Response = true; paired.Key = key; }
            else if (!recent.Any(x => x.Key == key)) Remember(new(key, activeTurn, usage, total, true));
            return true;
        }
        if (type != "event_msg" || kind != "token_count") return true;
        var info = p.Get("info");
        if (info.ValueKind != JsonValueKind.Object) return true; // Quota-only event.
        Counts? cumulative = Counts.Parse(info.Get("total_token_usage"));
        var last = info.Get("last_token_usage");
        Counts? amount = Counts.Parse(last);
        if (amount is null && last.ValueKind == JsonValueKind.Object) return false;
        if (amount is null && cumulative is { } sum)
            amount = checkpoint is { } old && sum.Covers(old) ? sum.Minus(old) : sum;
        if (amount is null) return false;
        var match = Pair(turn, amount.Value, cumulative, false);
        bool repeated = cumulative is not null && cumulative == checkpoint;
        checkpoint = cumulative ?? checkpoint;
        string legacyModel = p.Get("model").Text();
        if (legacyModel.Length == 0) legacyModel = info.Get("model").Text();
        if (match is not null)
        {
            match.Paired = true;
            if (legacyModel.Length > 0) ledger.FillModel(Owner,match.Key,legacyModel);
            return true;
        }
        if (repeated || amount.Value.Total == 0) return true;
        var legacyKey = Digest($"l:{time:O}:{cumulative}:{amount}");
        Store(legacyKey, time, legacyModel.Length == 0 ? model : legacyModel, amount.Value, cutoff, null);
        Remember(new(legacyKey, turn, amount.Value, cumulative, false));
        return true;
    }
}
