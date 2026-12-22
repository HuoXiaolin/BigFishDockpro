using System.Globalization;
using BrimDeck.Core;

// A read-only last resort for local Codex sessions. Never seed the downloaded
// catalog, advance its refresh date, or write the user's manual price file.
internal sealed class CodexPricing(Pricing catalog, bool chatGptAccount)
{
    const decimal Million = 1_000_000m;
    const long ShortLimit = 272_000;

    // 2026-12-22 standard API prices in USD per million tokens. Check the model pages at
    // https://developers.openai.com/api/docs/pricing/ when updating this snapshot.
    static ModelPrice Rate(string id, decimal input, decimal output, decimal read,
                           decimal? write = null, bool longContext = false)
    {
        TokenPrices Unit(decimal scale, decimal outputScale) =>
            new(input * scale / Million, output * outputScale / Million, read * scale / Million,
                (write ?? input) * scale / Million, null);
        return new("openai/" + id, Unit(1, 1),
            longContext ? [new PriceTier(ShortLimit + 1, Unit(2, 1.5m))] : []);
    }

    static readonly Dictionary<string, ModelPrice> BuiltIns = new ModelPrice[]
    {
        Rate("gpt-6.3-astra", 8, 40, .4m, 10, true),
        Rate("gpt-6.2-astra", 8, 40, .4m, 10, true),
        Rate("gpt-6.2-sol", 2, 10, .1m, 2.5m, true),
        Rate("gpt-6.1-sol", 2, 10, .1m, 2.5m, true),
        Rate("gpt-6.1-terra", 1, 5, .05m, 1.25m, true),
        Rate("gpt-6-astra", 10, 50, 1, 12.5m, true),
        Rate("gpt-6-sol", 2, 10, .2m, 2.5m, true),
        Rate("gpt-6-luna", .1m, .5m, .01m, .125m, true),
        Rate("gpt-5.6-sol", 5, 30, .5m, 6.25m, true),
        Rate("gpt-5.6-terra", 2, 12, .2m, 2.5m, true),
        Rate("gpt-5.6-luna", .2m, 1.2m, .02m, .25m, true),
        Rate("gpt-5.5", 5, 30, .5m, longContext: true),
        Rate("gpt-5.4", 2.5m, 15, .25m, longContext: true),
        Rate("gpt-5.4-mini", .75m, 4.5m, .075m),
        Rate("gpt-5.4-nano", .2m, 1.25m, .02m),
        Rate("gpt-5.3-codex", 1.75m, 14, .175m),
        Rate("gpt-5.2-codex", 1.75m, 14, .175m),
        Rate("gpt-5.2", 1.75m, 14, .175m),
        Rate("gpt-5.1-codex-max", 1.25m, 10, .125m),
        Rate("gpt-5.1-codex", 1.25m, 10, .125m),
        Rate("gpt-5.1-codex-mini", .25m, 2, .025m),
        Rate("gpt-5-codex", 1.25m, 10, .125m),
    }.ToDictionary(m => m.Model["openai/".Length..], StringComparer.OrdinalIgnoreCase);

    internal static IEnumerable<ModelPrice> MissingFrom(Pricing prices) =>
        BuiltIns.Where(pair => prices.Find(pair.Value.Model) == null && !prices.IsManual(pair.Key))
                .Select(pair => pair.Value);

    // Only remove a known provider prefix and a complete date. Never infer
    // a model from its family, subscription plan or the user's current settings.
    static string BaseId(string model)
    {
        var id = model.Trim();
        if (id.StartsWith("openai/", StringComparison.OrdinalIgnoreCase)) id = id[7..];
        if (id.Length > 11 && id[^11] == '-' && DateOnly.TryParseExact(id.AsSpan(id.Length - 10),
            "yyyy-MM-dd", CultureInfo.InvariantCulture, DateTimeStyles.None, out _)) return id[..^11];
        if (id.Length > 9 && id[^9] == '-' && DateOnly.TryParseExact(id.AsSpan(id.Length - 8),
            "yyyyMMdd", CultureInfo.InvariantCulture, DateTimeStyles.None, out _)) return id[..^9];
        return id;
    }

    // Scope lookup to one provider snapshot. The day/hour/week projections
    // share the same resolved prices, and an editor change applies next refresh.
    readonly Dictionary<string, (ModelPrice? Source, ModelPrice? Backup)> resolved = new(StringComparer.OrdinalIgnoreCase);

    (ModelPrice? Source, ModelPrice? Backup) Resolve(TokenEntry entry)
    {
        if (resolved.TryGetValue(entry.Model, out var pair)) return pair;
        var id = BaseId(entry.Model);
        var backup = BuiltIns.GetValueOrDefault(id);
        var source = catalog.Match(entry);
        if (backup != null && (source == null || !catalog.IsManual(source.Model)))
        {
            if (catalog.IsManual(id)) source = catalog.Find(id);
            else if (catalog.IsManual(backup.Model)) source = catalog.Find(backup.Model);
            else if (source == null || !source.Model.StartsWith("openai/", StringComparison.OrdinalIgnoreCase))
                source = catalog.Match(entry with { Model = backup.Model });
        }
        // Manual rates are flat. Expand their default cache prices once per
        // model, instead of allocating a price record for every projection.
        if (source != null && catalog.IsManual(source.Model))
            source = source with { Prices = catalog.Effective(source, source.Prices) };
        return resolved[entry.Model] = (source, backup);
    }

    static TokenPrices? ForPrompt(ModelPrice? model, long prompt, bool standardLimit = false)
    {
        if (model == null) return null;
        for (int i = model.Tiers.Count - 1; i >= 0; --i)
        {
            var tier = model.Tiers[i];
            // Some feeds use the last short-context count as the long tier minimum.
            if (standardLimit && prompt == ShortLimit && tier.MinimumPromptTokens == ShortLimit) continue;
            if (prompt >= tier.MinimumPromptTokens) return tier.Prices;
        }
        return model.Prices;
    }

    internal CostSummary Summarize(List<TokenEntry> entries, out int builtIn, out int freeReviews)
    {
        decimal total = 0;
        int reported = 0, estimated = 0, unpriced = 0;
        builtIn = freeReviews = 0;
        foreach (var entry in entries)
        {
            if (entry.ReportedCostUsd is { } amount) { total += amount; reported++; continue; }
            if (string.IsNullOrWhiteSpace(entry.Model) || entry.Model == "unknown") { unpriced++; continue; }
            var (source, backup) = Resolve(entry);
            if (chatGptAccount && entry.Model == "codex-auto-review" && source == null)
            {
                // ChatGPT auto-review safety checks do not consume plan quota.
                freeReviews++;
                continue;
            }
            long prompt = entry.Total - entry.Output;
            var rate = ForPrompt(source, prompt, backup?.Tiers.Count > 0);
            bool needsBackup = rate == null || entry.CacheRead > 0 && rate.CacheRead == null ||
                               entry.CacheWrite > 0 && rate.CacheWrite == null;
            var fallback = needsBackup ? ForPrompt(backup, prompt) : null;
            rate ??= fallback;
            if (rate == null || needsBackup && fallback == null || entry.CacheWriteHour > 0 && rate.CacheWriteHour == null)
            { unpriced++; continue; }
            if (needsBackup) builtIn++;
            total += entry.Input * rate.Input + entry.Output * rate.Output +
                entry.CacheRead * (rate.CacheRead ?? fallback?.CacheRead ?? 0) +
                entry.CacheWrite * (rate.CacheWrite ?? fallback?.CacheWrite ?? 0) +
                entry.CacheWriteHour * (rate.CacheWriteHour ?? 0);
            estimated++;
        }
        return new(total, reported, estimated, unpriced);
    }
}
