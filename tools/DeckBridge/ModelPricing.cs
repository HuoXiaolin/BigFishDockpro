using System.Globalization;
using System.IO;
using System.Text.Json;
using BrimDeck.Core;

internal static partial class Program
{
    static bool AutoPrices = true, PriceEditor;
    static CancellationTokenSource? UpdatingPrices;
    static DateTimeOffset? LastAutomaticAttempt;
    const decimal Million = 1_000_000m;

    static void ReleasePrices()
    {
        UpdatingPrices?.Cancel();
        UpdatingPrices = null;
        Prices?.Dispose();
        Prices = null;
        LastAutomaticAttempt = null;
    }

    static void PriceStatus(string message = "", bool includeModels = false)
    {
        if (!PriceEditor) return;
        var prices = Prices;
        bool codex = Providers.Contains(nameof(ProviderId.Codex));
        object Describe(ModelPrice m, bool builtIn) => new
        {
            model = m.Model, manual = !builtIn && prices!.IsManual(m.Model), builtIn, tiered = m.Tiers.Count != 0,
            input = m.Prices.Input * Million, output = m.Prices.Output * Million,
            cacheRead = m.Prices.CacheRead * Million, cacheWrite = m.Prices.CacheWrite * Million,
            cacheWriteHour = m.Prices.CacheWriteHour * Million
        };
        var models = includeModels && prices != null
            ? prices.Models.Select(m => Describe(m, false)).Concat(codex
                ? CodexPricing.MissingFrom(prices).Select(m => Describe(m, true)) : []).ToArray()
            : null;
        Emit(new { type = "prices", busy = UpdatingPrices != null, message, codex,
                   updated = prices?.UpdatedAt?.ToUnixTimeSeconds(), error = prices?.LastError,
                   warning = prices?.ManualLoadWarning, models });
    }

    static async Task UpdatePrices(bool force)
    {
        var prices = Prices ??= new Pricing(Data);
        if (UpdatingPrices != null) { if (force) PriceStatus(); return; }
        // A restart must not turn the daily update into a request on every login.
        var now = DateTimeOffset.UtcNow;
        if (!force && (!AutoPrices || !prices.IsStale ||
            LastAutomaticAttempt is { } last && now >= last && now - last < TimeSpan.FromMinutes(30))) return;
        LastAutomaticAttempt = now;
        using var source = new CancellationTokenSource(TimeSpan.FromSeconds(55));
        UpdatingPrices = source;
        PriceStatus();
        var previous = prices.UpdatedAt;
        string result;
        try
        {
            await prices.RefreshAsync(force: true, cancellation: source.Token);
            result = prices.LastError ?? (prices.UpdatedAt != previous ? "价格目录已更新。" : "未取得新的价格目录。");
            if (prices.LastError != null && prices.UpdatedAt == null)
                result = "未能下载在线目录，保留现有单价。";
        }
        catch (OperationCanceledException) { result = "价格更新已中止，保留可用单价。"; }
        catch (OutOfMemoryException) { result = "价格目录超过组件内存预算，保留可用单价。"; }
        catch (Exception ex) when (ex is InvalidOperationException or FormatException or OverflowException)
        { result = "在线价格数据格式异常，保留可用单价。"; }
        catch (Exception) { result = "暂时无法更新价格，保留可用单价。"; }
        finally { if (UpdatingPrices == source) UpdatingPrices = null; }
        if (Prices != prices) return;
        if (AiEnabled && prices.UpdatedAt != previous) NextAi = DateTimeOffset.MinValue;
        PriceStatus(result, true);
    }

    static decimal? UnitPrice(JsonElement request, string name, bool required = false)
    {
        var value = request.Get(name).Text().Trim();
        if (!required && value.Length == 0) return null;
        if (value.Length > 24 || !decimal.TryParse(value, NumberStyles.AllowDecimalPoint,
            CultureInfo.InvariantCulture, out var price) || price < 0 || price > 1000 * Million)
            throw new FormatException();
        return price / Million;
    }

    static void RestoreCatalogPrice(string model)
    {
        if (Prices == null || Prices.ManualLoadWarning != null || !Prices.IsManual(model))
            throw new InvalidDataException();
        // Keep the pinned pricing library untouched. Its file is a JSON list.
        // Preserve all fields of the other overrides and replace it atomically.
        var file = Path.Combine(Data, "manual-model-prices.json");
        using var doc = JsonDocument.Parse(File.ReadAllBytes(file));
        var entries = doc.RootElement.EnumerateArray().Where(row =>
            !string.Equals(row.GetProperty("Model").GetString(), model, StringComparison.OrdinalIgnoreCase)).ToArray();
        if (entries.Length + 1 != doc.RootElement.GetArrayLength()) throw new InvalidDataException();
        var tmp = file + ".tmp";
        File.WriteAllBytes(tmp, JsonSerializer.SerializeToUtf8Bytes(entries));
        File.Move(tmp, file, true);
        var replacement = new Pricing(Data);
        Prices.Dispose();
        Prices = replacement;
    }

    static async Task PriceCommand(JsonElement q)
    {
        if (!PriceEditor) return;
        try
        {
            Prices ??= new Pricing(Data);
            var action = q.Get("action").Text();
            if (action == "list") { PriceStatus(includeModels:true); return; }
            if (UpdatingPrices != null) { PriceStatus("正在更新价格目录。"); return; }
            if (action == "update") { await UpdatePrices(true); return; }
            var model = q.Get("model").Text().Trim();
            if (action == "restore") RestoreCatalogPrice(model);
            else if (action == "save")
            {
                var rate = new TokenPrices(UnitPrice(q, "input", true)!.Value, UnitPrice(q, "output", true)!.Value,
                    UnitPrice(q, "cacheRead"), UnitPrice(q, "cacheWrite"), UnitPrice(q, "cacheWriteHour"));
                if (!Prices.TrySetManual(model, rate, Flag(q, "replace"), out var error))
                { PriceStatus(error ?? "手动价格保存失败。"); return; }
            }
            else { PriceStatus("不支持的价格操作。"); return; }
            CodexTotals.Invalidate();
            if (AiEnabled) NextAi = DateTimeOffset.MinValue;
            PriceStatus(action == "save" ? "手动单价已保存。" : "已取消手动定价。", true);
        }
        catch (FormatException) { PriceStatus("请填写非负单价，输入和输出价格均为必填。"); }
        catch (Exception) { PriceStatus("无法读取或保存价格，请检查本机价格文件。"); }
    }
}
