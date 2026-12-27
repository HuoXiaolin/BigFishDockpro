using System.Runtime.CompilerServices;

namespace BrimDeck.Core;

// Each file has its own replay identity. Copies in forked files share a hash
// chain so that deleting a file can expose the other copy without rescanning it.
public sealed class CodexLedger
{
    const int Page = 1024;
    struct Row
    {
        public Guid Key;
        public long Ticks;
        public int Owner, Next, Model;
        public uint Input, Read, Write, Output;
    }
    readonly List<Row[]> pages = [];
    readonly int[] heads = new int[65536];
    readonly Dictionary<string,int> names = new(StringComparer.Ordinal);
    readonly List<string> models = [];
    readonly Dictionary<int,TokenEntry> wide = [];
    int free, nextOwner;
    public int Count { get; private set; }
    public long Revision { get; private set; }
    internal int NewOwner() => ++nextOwner;
    ref Row At(int i) => ref pages[(i-1)/Page][(i-1)%Page];
    static int Bucket(Guid key) => key.GetHashCode() & 65535;

    int Find(int owner, Guid key)
    {
        for (int i=heads[Bucket(key)]; i!=0; i=At(i).Next)
            if (At(i).Owner==owner && At(i).Key==key) return i;
        return 0;
    }
    int ModelId(string name)
    {
        if (names.TryGetValue(name, out int id)) return id;
        models.Add(name);
        return names[name] = models.Count-1;
    }
    internal void FillModel(int owner, Guid key, string model)
    {
        int i=Find(owner,key);
        if (i==0 || models[At(i).Model]!="unknown") return;
        At(i).Model=ModelId(model);
        if (wide.TryGetValue(i,out var entry)) wide[i]=entry with {Model=model};
        Revision++;
    }
    TokenEntry Entry(int i)
    {
        ref var row=ref At(i);
        return wide.GetValueOrDefault(i) ?? new TokenEntry("",new DateTimeOffset(row.Ticks,TimeSpan.Zero),
            models[row.Model],row.Input,row.Read,row.Write,0,row.Output);
    }
    long Total(int i)
    {
        ref var r=ref At(i);
        return wide.TryGetValue(i,out var entry) ? entry.Total : (long)r.Input+r.Read+r.Write+r.Output;
    }
    internal void Store(int owner, Guid key, TokenEntry entry, Guid? legacy)
    {
        int i=Find(owner,key);
        int previous=legacy is Guid old ? Find(owner,old) : 0;
        if (previous!=0)
        {
            if (entry.Model=="unknown") entry=entry with {Model=models[At(previous).Model]};
            Remove(previous);
        }
        if (i!=0)
        {
            var prior=Entry(i);
            if (entry.Total<prior.Total) return;
            entry=entry with {Time=prior.Time,Model=prior.Model=="unknown"?entry.Model:prior.Model};
            if (entry==prior) return;
            Revision++;
        }
        else
        {
            int bucket=Bucket(key);
            for (int j=heads[bucket]; j!=0; j=At(j).Next)
                if (At(j).Key==key) { Revision++; break; }
            if (free!=0) { i=free; free=At(i).Next; Revision++; }
            else
            {
                if (Count%Page==0) pages.Add(new Row[Page]);
                i=++Count;
            }
            At(i)=new Row { Owner=owner,Key=key,Next=heads[bucket] };
            heads[bucket]=i;
        }
        ref var r=ref At(i);
        r.Ticks=entry.Time.UtcTicks;
        r.Model=ModelId(entry.Model);
        // Common counts fit in a compact row. Never narrow exceptional counters.
        if ((entry.Input|entry.CacheRead|entry.CacheWrite|entry.Output)>uint.MaxValue)
            wide[i]=entry;
        else
        {
            wide.Remove(i);
            r.Input=(uint)entry.Input; r.Read=(uint)entry.CacheRead;
            r.Write=(uint)entry.CacheWrite; r.Output=(uint)entry.Output;
        }
    }
    void Remove(int i)
    {
        ref var row=ref At(i);
        ref int link=ref heads[Bucket(row.Key)];
        while (link!=i) link=ref At(link).Next;
        link=row.Next;
        wide.Remove(i);
        row.Owner=0; row.Next=free; free=i;
        Revision++;
    }
    internal void Prune(HashSet<int> owners, DateTimeOffset cutoff)
    {
        for (int i=1;i<=Count;i++)
        {
            ref var r=ref At(i);
            if (r.Owner!=0 && (r.Ticks<cutoff.UtcTicks || !owners.Contains(r.Owner))) Remove(i);
        }
    }
    bool Winner(int i)
    {
        ref var r=ref At(i);
        if (r.Owner==0) return false;
        for (int j=heads[Bucket(r.Key)];j!=0;j=At(j).Next)
        {
            if (j==i || At(j).Key!=r.Key) continue;
            int cmp=Total(j).CompareTo(Total(i));
            if (cmp==0) cmp=(models[r.Model]=="unknown").CompareTo(models[At(j).Model]=="unknown");
            if (cmp>0 || cmp==0 && j<i) return false;
        }
        return true;
    }
    public IEnumerable<TokenEntry> Since(int position)
    {
        for (int i=position+1;i<=Count;i++)
            if (Winner(i)) yield return Entry(i);
    }

    // BrimDeck's pinned snapshot is sealed and copies the list reference.
    // Only the bridge opts into streaming; standalone readers retain the list API.
    static readonly ConditionalWeakTable<List<TokenEntry>,CodexLedger> streams=new();
    public static bool StreamSnapshots { get; set; }
    public static CodexLedger? Stream(ProviderSnapshot s) => streams.TryGetValue(s.Entries,out var ledger)?ledger:null;
    internal List<TokenEntry> Snapshot()
    {
        if (!StreamSnapshots) return Since(0).OrderBy(e=>e.Time).ToList();
        var handle=new List<TokenEntry>();
        streams.Add(handle,this);
        return handle;
    }
}
