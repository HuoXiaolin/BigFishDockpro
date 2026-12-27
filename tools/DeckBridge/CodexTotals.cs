using BrimDeck.Core;
using System.Runtime.CompilerServices;

// Price each response at its own prompt tier, once. Keep only the bounded
// display aggregates, never a second copy of all calls in day/hour groups.
internal sealed class CodexTotals
{
    sealed class Sum
    {
        long input, output, read, write;
        int records, builtIn, free, unpriced, estimated;
        decimal cost;
        public void Add(TokenEntry row, CostSummary charge, int backup, int reviews)
        {
            input+=row.Input; output+=row.Output; read+=row.CacheRead; write+=row.CacheWrite;
            records++; builtIn+=backup; free+=reviews;
            cost+=charge.Amount; unpriced+=charge.Unpriced; estimated+=charge.Estimated;
        }
        public object Json() => new {tokens=input+output+read+write,input,output,cacheRead=read,cacheWrite=write,
            records,builtIn,freeReviews=free,cost=records==free || estimated>0 ? cost : (decimal?)null,
            estimated=estimated>0,unpriced};
    }
    readonly Dictionary<(DateTime Day,string Model),Sum> days=new();
    readonly Dictionary<DateTime,Sum> hours=new();
    readonly Sum today=new(),week=new();
    int position;
    long revision;
    DateTime day;
    bool subscribed;
    Pricing? prices;
    DateTimeOffset? updated;
    static readonly ConditionalWeakTable<CodexLedger,CodexTotals> cache=new();
    public static void Invalidate() => cache.Clear();

    public static CodexTotals Read(CodexLedger ledger, DateTime date, Pricing prices, bool subscribed)
    {
        if (!cache.TryGetValue(ledger,out var totals) || totals.revision!=ledger.Revision ||
            totals.day!=date || totals.prices!=prices || totals.updated!=prices.UpdatedAt || totals.subscribed!=subscribed)
        {
            totals=new() { revision=ledger.Revision, day=date, prices=prices, updated=prices.UpdatedAt, subscribed=subscribed };
            cache.AddOrUpdate(ledger,totals);
        }
        if (totals.position==ledger.Count) return totals;
        try
        {
            totals.Append(ledger,new CodexPricing(prices,subscribed));
            return totals;
        }
        catch { cache.Remove(ledger); throw; }
    }
    void Append(CodexLedger ledger, CodexPricing rates)
    {
        var single=new List<TokenEntry>(1);
        var yesterday=day.AddDays(-1);
        var start=day.AddDays(-6);
        foreach (var row in ledger.Since(position))
        {
            var time=row.Time.LocalDateTime;
            var key=(time.Date,row.Model);
            if (!days.TryGetValue(key,out var daily)) days[key]=daily=new();
            single.Clear(); single.Add(row);
            var charge=rates.Summarize(single,out int backup,out int reviews);
            daily.Add(row,charge,backup,reviews);
            if (time>=start) week.Add(row,charge,backup,reviews);
            if (time>=day) today.Add(row,charge,backup,reviews);
            if (time<yesterday) continue;
            var hour=time.Date.AddHours(time.Hour);
            if (!hours.TryGetValue(hour,out var bucket)) hours[hour]=bucket=new();
            bucket.Add(row,charge,backup,reviews);
        }
        position=ledger.Count;
    }
    public object Today => today.Json();
    public object Week => week.Json();
    public object Hours => hours.OrderBy(x=>x.Key).Select(x=>new {date=x.Key.ToString("yyyy-MM-dd'T'HH"),summary=x.Value.Json()}).ToArray();
    public object Days => days.OrderBy(x=>x.Key.Day).Select(x=>new {date=x.Key.Day.ToString("yyyy-MM-dd"),model=x.Key.Model,summary=x.Value.Json()}).ToArray();
}
