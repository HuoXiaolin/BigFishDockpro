// System-wide GPU adapter gauges. A process-local DXGI budget is not a GPU usage counter.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Runtime.InteropServices;

internal static partial class HardwareSensors {
    sealed class MemoryValue : Value {
        public ulong used_bytes {get;set;}
        public ulong? total_bytes {get;set;}

        public static MemoryValue FromBytes(ulong used,ulong total,string source) {
            return new MemoryValue {
                used_bytes=used, total_bytes=total>0 ? (ulong?)total : null,
                value=total>0 ? (double?)Math.Round(Math.Min(100,used*100.0/total),1) : null,
                source=source,label="显存占用"
            };
        }
    }

    // The helper is built for x64. PDH_FMT_COUNTERVALUE aligns its 64-bit union on 8 bytes.
    [StructLayout(LayoutKind.Sequential)]
    struct CounterItem { public IntPtr name; public uint status; public long bytes; }
    [DllImport("pdh.dll",CharSet=CharSet.Unicode)]
    static extern uint PdhOpenQueryW(string data,UIntPtr user,out IntPtr query);
    [DllImport("pdh.dll",CharSet=CharSet.Unicode)]
    static extern uint PdhAddEnglishCounterW(IntPtr query,string path,UIntPtr user,out IntPtr counter);
    [DllImport("pdh.dll")] static extern uint PdhCollectQueryData(IntPtr query);
    [DllImport("pdh.dll")] static extern uint PdhCloseQuery(IntPtr query);
    [DllImport("pdh.dll",CharSet=CharSet.Unicode)]
    static extern uint PdhGetFormattedCounterArrayW(IntPtr counter,uint format,ref uint size,out uint count,IntPtr data);

    static Dictionary<ulong,ulong> AdapterGauges(IntPtr counter) {
        var values=new Dictionary<ulong,ulong>();
        if(counter==IntPtr.Zero)return values;
        uint size=0,count;
        const uint large=0x400,moreData=0x800007d2;
        if(PdhGetFormattedCounterArrayW(counter,large,ref size,out count,IntPtr.Zero)!=moreData)return values;
        int stride=Marshal.SizeOf(typeof(CounterItem));
        for(int attempt=0;attempt<2 && size>0 && size<=1048576;attempt++) {
            var buffer=Marshal.AllocHGlobal((int)size);
            try {
                uint capacity=size, status=PdhGetFormattedCounterArrayW(counter,large,ref size,out count,buffer);
                if(status==moreData)continue;
                if(status!=0 || count>capacity/stride)break;
                for(int i=0;i<count;i++) {
                    var item=(CounterItem)Marshal.PtrToStructure(IntPtr.Add(buffer,i*stride),typeof(CounterItem));
                    if(item.status>1 || item.bytes<0 || item.name==IntPtr.Zero)continue;
                    var parts=Marshal.PtrToStringUni(item.name).Split('_');
                    uint high,low;
                    if(parts.Length!=5 || parts[0]!="luid" || parts[3]!="phys"
                        || !UInt32.TryParse(parts[1].Replace("0x",""),NumberStyles.HexNumber,CultureInfo.InvariantCulture,out high)
                        || !UInt32.TryParse(parts[2].Replace("0x",""),NumberStyles.HexNumber,CultureInfo.InvariantCulture,out low))continue;
                    ulong id=((ulong)high<<32)|low, previous;
                    values.TryGetValue(id,out previous);
                    values[id]=previous+(ulong)item.bytes;
                }
                break;
            } finally {Marshal.FreeHGlobal(buffer);}
        }
        return values;
    }

    static Dictionary<ulong,MemoryValue> AdapterMemory() {
        var result=new Dictionary<ulong,MemoryValue>();
        IntPtr query,dedicated,shared;
        if(PdhOpenQueryW(null,UIntPtr.Zero,out query)!=0)return result;
        try {
            if(PdhAddEnglishCounterW(query,@"\GPU Adapter Memory(*)\Dedicated Usage",UIntPtr.Zero,out dedicated)!=0)dedicated=IntPtr.Zero;
            if(PdhAddEnglishCounterW(query,@"\GPU Adapter Memory(*)\Shared Usage",UIntPtr.Zero,out shared)!=0)shared=IntPtr.Zero;
            if(PdhCollectQueryData(query)!=0)return result;
            var local=AdapterGauges(dedicated);
            var system=AdapterGauges(shared);
            foreach(ulong id in local.Keys.Union(system.Keys)) {
                var adapter=new AdapterLuid {low=(uint)id,high=unchecked((int)(id>>32))};
                if(D3DKMTOpenAdapterFromLuid(ref adapter)!=0)continue;
                var buffer=Marshal.AllocHGlobal(24);
                try {
                    // KMTQAITYPE_ADAPTERTYPE (15): ignore software adapters.
                    var info=new Info {handle=adapter.handle,type=15,buffer=buffer,size=4};
                    if(D3DKMTQueryAdapterInfo(ref info)==0 && (Marshal.ReadInt32(buffer)&4)!=0)continue;
                    info.type=3;info.size=24; // KMTQAITYPE_GETSEGMENTSIZE, bytes
                    bool known=D3DKMTQueryAdapterInfo(ref info)==0;
                    ulong total=known ? (ulong)Marshal.ReadInt64(buffer)+(ulong)Marshal.ReadInt64(buffer,8) : 0;
                    ulong used;
                    bool useShared=known && total==0;
                    if(useShared)total=(ulong)Marshal.ReadInt64(buffer,16);
                    if(!(useShared?system:local).TryGetValue(id,out used))continue;
                    result[id]=MemoryValue.FromBytes(used,total,"Windows 显卡驱动 · "+(useShared?"共享显存":"专用显存")+" · LUID "+id.ToString("X"));
                } finally {Marshal.FreeHGlobal(buffer);D3DKMTCloseAdapter(ref adapter.handle);}
            }
        } finally {PdhCloseQuery(query);}
        return result;
    }

    static MemoryValue SelectedMemory(Dictionary<ulong,MemoryValue> memory,ulong? target) {
        if(!target.HasValue)return memory.OrderByDescending(k=>k.Value.used_bytes).ThenBy(k=>k.Key).Select(k=>k.Value).FirstOrDefault();
        MemoryValue found;
        if(memory.TryGetValue(target.Value,out found))return found;
        var address=PciAddress(target.Value);
        if(!address.HasValue)return null;
        foreach(var pair in memory) {
            var alias=PciAddress(pair.Key);
            if(alias.HasValue && alias.Value.Equals(address.Value))return pair.Value;
        }
        return null;
    }
}
