// Read-only reset-card metadata. No card consumption or account mutation.
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text.Json;
using BrimDeck.Core;

internal sealed record ResetCreditReading(int? Available, string[] Expiries, string Status, DateTimeOffset? UpdatedAt = null);

internal static class CodexResetCredits
{
    const string Origin = "https://chatgpt.com/backend-api/wham/";
    const int MaxBody = 256 * 1024;
    static string checkedAccount = "";
    static DateTimeOffset nextPeriodCheck;
    static DateTimeOffset? cachedPeriod;
    internal static ResetCreditReading Missing(string status = "unavailable") => new(null, [], status);

    internal static ResetCreditReading? Parse(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Object) return null;
        if (root.TryGetProperty("rate_limit_reset_credits", out var embedded)) root = embedded;
        var count = root.Get("available_count").Number();
        if (count is null || !double.IsFinite(count.Value) || count < 0 || count > 100_000) return null;
        var expiries = root.Get("credits").Items()
            .Where(c => c.Get("status").Text() is "" or "available")
            .Select(c => c.Get("expires_at").Date())
            .Where(d => d.HasValue).Select(d => d!.Value).Order()
            .Take(128).Select(d => d.ToUniversalTime().ToString("O")).ToArray();
        return new((int)Math.Floor(count.Value), expiries, "ok", DateTimeOffset.UtcNow);
    }

    static DateTimeOffset? PeriodEnd(JsonElement account)
    {
        var subscription = account.Get("subscription");
        return account.Get("chatgpt_subscription_active_until").Date()
            ?? account.Get("subscription_period_end").Date()
            ?? account.Get("subscription_expires_at").Date()
            ?? subscription.Get("current_period_end").Date()
            ?? subscription.Get("expires_at").Date();
    }

    static JsonElement SessionClaims(string jwt)
    {
        var fields = jwt.Split('.');
        if (fields.Length != 3 || fields[1].Length is 0 or > 65536) return default;
        try
        {
            var encoded = fields[1].Replace('-', '+').Replace('_', '/');
            using var payload = JsonDocument.Parse(Convert.FromBase64String(encoded.PadRight((encoded.Length+3)/4*4, '=')));
            var claims = payload.RootElement.Get("https://api.openai.com/auth");
            return claims.ValueKind == JsonValueKind.Object ? claims.Clone() : default;
        }
        catch (FormatException) { return default; }
        catch (JsonException) { return default; }
    }

    static DateTimeOffset? SessionPeriodEnd(JsonElement claims, string accountId)
    {
        if (accountId.Length != 0 && claims.Get("chatgpt_account_id").Text() != accountId) return null;
        var end = PeriodEnd(claims);
        return end > DateTimeOffset.UtcNow ? end : null;
    }

    // A failed local history scan can prevent the primary reader from ever reaching
    // the account endpoint. Reuse the existing /usage reply, without another request.
    internal static void RecoverQuota(ProviderSnapshot quota, JsonElement usage, DateTimeOffset now)
    {
        if (quota.Id != ProviderId.Codex || quota.LiveQuota) return;
        var windows = QuotaParser.Codex(usage, now, true);
        if (windows.Count == 0) return;
        quota.Quotas = windows;
        quota.LiveQuota = true;
        quota.IsStale = false;
        quota.QuotaTime = now;
        quota.Plan = usage.Get("plan_type").Text();
        quota.PlanSource = quota.Source = "Codex 账户";
        quota.Status = quota.StatusLabel = "已连接";
    }

    internal static async Task<(ResetCreditReading Credits, string Plan, DateTimeOffset? PeriodEnd, string AccountKey)> ReadAsync(CancellationToken cancellation, ProviderSnapshot quota)
    {
        bool readPlan = !quota.LiveQuota || string.IsNullOrWhiteSpace(quota.Plan);
        ResetCreditReading? credits = null;
        var plan = "";
        var accountKey = "";
        DateTimeOffset? periodEnd = null;
        try
        {
            var path = Path.Combine(DataLocations.Detect().CodexHome, "auth.json");
            if (!File.Exists(path) || new FileInfo(path).Length > 1024 * 1024) return (Missing("signin"), plan, null, "");
            using var auth = JsonDocument.Parse(await File.ReadAllTextAsync(path, cancellation));
            var tokens = auth.RootElement.Get("tokens");
            var token = tokens.Get("access_token").Text();
            if (token.Length == 0) return (Missing("signin"), plan, null, "");
            var account = tokens.Get("account_id").Text();
            var identity = SessionClaims(tokens.Get("id_token").Text());
            var access = SessionClaims(token);
            var binding = account.Length > 0 ? account : access.Get("chatgpt_account_id").Text();
            if (binding.Length == 0) binding = identity.Get("chatgpt_account_id").Text();
            if (binding.Length > 0)
                accountKey = Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(
                    System.Text.Encoding.UTF8.GetBytes("BigFishDock/subscription/" + binding)));
            periodEnd = SessionPeriodEnd(identity, binding) ?? SessionPeriodEnd(access, binding);
            bool checkedRecently = account.Length != 0 && account == checkedAccount && DateTimeOffset.UtcNow < nextPeriodCheck;
            if (!periodEnd.HasValue && checkedRecently && cachedPeriod > DateTimeOffset.UtcNow) periodEnd = cachedPeriod;
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
            timeout.CancelAfter(TimeSpan.FromSeconds(8));
            using var handler = new HttpClientHandler { AllowAutoRedirect = false };
            using var client = new HttpClient(handler);
            foreach (var endpoint in new[] { "rate-limit-reset-credits", "usage" })
            {
                if (endpoint == "usage" && credits is not null && !readPlan && (periodEnd.HasValue || checkedRecently)) break;
                if (endpoint == "usage" && account.Length != 0)
                {
                    checkedAccount = account;
                    cachedPeriod = periodEnd;
                    nextPeriodCheck = DateTimeOffset.UtcNow.AddMinutes(15);
                }
                using var request = new HttpRequestMessage(HttpMethod.Get, Origin + endpoint);
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
                request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
                if (account.Length > 0) request.Headers.TryAddWithoutValidation("ChatGPT-Account-Id", account);
                using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
                if (response.StatusCode == HttpStatusCode.Unauthorized)
                {
                    checkedAccount = ""; cachedPeriod = null;
                    return (credits ?? Missing("signin"), plan, null, "");
                }
                if (!response.IsSuccessStatusCode) continue;
                if (response.Content.Headers.ContentLength > MaxBody) continue;
                await using var body = await response.Content.ReadAsStreamAsync(timeout.Token);
                using var data = new MemoryStream();var buffer = new byte[8192];
                int read;
                while ((read = await body.ReadAsync(buffer, timeout.Token)) > 0)
                {
                    if (data.Length + read > MaxBody) throw new InvalidDataException();
                    data.Write(buffer, 0, read);
                }
                using var doc = JsonDocument.Parse(data.ToArray());
                // The account can report a plan even when it has no quota window or reset cards.
                if (endpoint == "usage")
                {
                    if (readPlan) plan = doc.RootElement.Get("plan_type").Text();
                    RecoverQuota(quota, doc.RootElement, DateTimeOffset.Now);
                    periodEnd = PeriodEnd(doc.RootElement) ?? periodEnd;
                    if (account.Length != 0) cachedPeriod = periodEnd;
                }
                credits ??= Parse(doc.RootElement);
                if (credits is not null && periodEnd.HasValue && (!readPlan || plan.Length > 0)) break;
            }
            return (credits ?? Missing("not_provided"), plan, periodEnd, accountKey);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { throw; }
        catch (Exception) { return (credits ?? Missing(), plan, periodEnd, accountKey); }
    }

    internal static void SelfTest()
    {
        var now = DateTimeOffset.UtcNow;
        using var usage = JsonDocument.Parse("""{"plan_type":"prolite","rate_limit":{"primary_window":{"used_percent":19,"limit_window_seconds":604800,"reset_after_seconds":3600},"secondary_window":{"used_percent":0,"limit_window_seconds":18000}}}""");
        var quota = new ProviderSnapshot(ProviderId.Codex) { StatusLabel = "读取失败", UsageAvailable = false, IsStale = true };
        using var noWindows = JsonDocument.Parse("""{"plan_type":"prolite","rate_limit":{"primary_window":null}}""");
        RecoverQuota(quota, noWindows.RootElement, now);
        if (quota.LiveQuota || quota.Quotas.Count > 0) throw new Exception("missing quota is not zero");
        RecoverQuota(quota, usage.RootElement, now);
        if (!quota.LiveQuota || quota.IsStale || quota.UsageAvailable || quota.QuotaTime != now ||
            quota.Plan != "prolite" || quota.Quotas.Count != 2 || quota.Quotas[0].Remaining != 81 ||
            quota.Quotas[0].ResetAt != now.AddHours(1) || quota.Quotas[1].Remaining != 100)
            throw new Exception("account windows must survive unavailable local statistics");
        RecoverQuota(quota, usage.RootElement, now.AddMinutes(1));
        if (quota.QuotaTime != now) throw new Exception("never replace a live quota with a secondary read");
        var expected = DateTimeOffset.UtcNow.AddYears(1);
        using var subscription = JsonDocument.Parse(JsonSerializer.Serialize(new Dictionary<string, object> {
            ["https://api.openai.com/auth"] = new { chatgpt_account_id = "sample", chatgpt_subscription_active_until = expected },
            ["exp"] = 1950000000
        }));
        var body = Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes(subscription.RootElement.GetRawText())).TrimEnd('=').Replace('+','-').Replace('/','_');
        var jwt = "sample." + body + ".sample";
        if (SessionPeriodEnd(SessionClaims(jwt), "sample") != expected ||
            SessionPeriodEnd(SessionClaims(jwt), "other") is not null || SessionPeriodEnd(SessionClaims("broken"), "sample") is not null)
            throw new Exception("subscription period and account binding");
        using var unrelated = JsonDocument.Parse("""{"exp":1950000000,"expires_at":"2031-01-01T00:00:00Z","credits":[{"expires_at":"2031-02-01T00:00:00Z"}],"rate_limit":{"reset_at":1950000000}}""");
        if (PeriodEnd(unrelated.RootElement) is not null) throw new Exception("unrelated expiry as subscription");
        using var data = JsonDocument.Parse("""{"available_count":2,"credits":[{"expires_at":"2026-12-02T01:00:00Z"},{"status":"available","expires_at":1796086800},{"status":"consumed","expires_at":"2026-12-01T01:00:00Z"}]}""");
        var result = Parse(data.RootElement);
        if (result?.Available != 2 || result.Expiries.Length != 2 || string.CompareOrdinal(result.Expiries[0], result.Expiries[1]) > 0) throw new Exception("reset credits parsing");
        foreach (var sample in new[] { "{}", "null", "{\"available_count\":-1}", "{\"available_count\":\"NaN\"}" })
        { using var invalid = JsonDocument.Parse(sample);if (Parse(invalid.RootElement) is not null) throw new Exception("unknown reset credits must not be zero"); }
        using var zero = JsonDocument.Parse("""{"rate_limit_reset_credits":{"available_count":0}}""");
        if (Parse(zero.RootElement)?.Available != 0) throw new Exception("zero reset credits");
    }
}
