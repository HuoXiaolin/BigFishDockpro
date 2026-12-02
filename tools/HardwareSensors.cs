// Physical readings only. No driver installation and no conversion from TDP or relative GPU power.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Management;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

internal static partial class HardwareSensors {
    class Value {
        public double? value {get;set;}
        public string source {get;set;}
        public string label {get;set;}
        public List<HardwareFans.Channel> channels {get;set;}
    }

    [StructLayout(LayoutKind.Sequential)]
    struct Adapter { public uint handle; public uint low; public int high; public uint sources; public int precise; }
    [StructLayout(LayoutKind.Sequential)]
    struct AdapterLuid { public uint low; public int high; public uint handle; }
    [StructLayout(LayoutKind.Sequential)]
    struct AdapterAddress { public uint bus, device, function; }
    [StructLayout(LayoutKind.Sequential)]
    struct EnumAdapters { public uint count; public IntPtr adapters; }
    [StructLayout(LayoutKind.Sequential)]
    struct Info { public uint handle; public int type; public IntPtr buffer; public uint size; }
    [StructLayout(LayoutKind.Sequential)]
    struct Perf {
        public uint physical;
        public ulong frequency,maxFrequency,overclock,bandwidth,pci;
        public uint rpm,powerPercent10,tempC10;
        public byte overrideState;
    }
    [DllImport("gdi32.dll")] static extern int D3DKMTEnumAdapters2(ref EnumAdapters args);
    [DllImport("gdi32.dll")] static extern int D3DKMTOpenAdapterFromLuid(ref AdapterLuid args);
    [DllImport("gdi32.dll")] static extern int D3DKMTQueryAdapterInfo(ref Info query);
    [DllImport("gdi32.dll")] static extern int D3DKMTCloseAdapter(ref uint handle);
    const DllImportSearchPath SystemOnly=DllImportSearchPath.System32;
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlInit_v2();
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlShutdown();
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetCount_v2(out uint n);
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetHandleByIndex_v2(uint i,out IntPtr dev);
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Ansi)] struct NvPciInfo {
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=16)] public string legacyId;
        public uint domain,bus,device,pciDevice,subsystem;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string busId;
    }
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetPciInfo_v3(IntPtr dev,out NvPciInfo pci);
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetPowerUsage(IntPtr dev,out uint mw);
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetTemperature(IntPtr dev,uint sensor,out uint deg);
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetClockInfo(IntPtr dev,uint clock,out uint mhz);
    [StructLayout(LayoutKind.Sequential)] struct NvMemory { public ulong total,free,used; }
    [DefaultDllImportSearchPaths(SystemOnly),DllImport("nvml.dll")] static extern int nvmlDeviceGetMemoryInfo(IntPtr dev,out NvMemory memory);

    static void Put(Dictionary<string,Value> data,string key,double value,string source,string label) {
        if (Double.IsNaN(value) || Double.IsInfinity(value) || value<0 || (key.EndsWith("temp") && (value<=0 || value>150)) || value>100000) return;
        Value old;
        if (!data.TryGetValue(key,out old) || (!(old is MemoryValue) && (!old.value.HasValue || value>old.value.Value)))
            data[key]=new Value{value=Math.Round(value,key.EndsWith("_power")?2:1),source=source,label=label};
    }

    static AdapterAddress? PciAddress(ulong luid) {
        var adapter = new AdapterLuid { low = (uint)luid, high = unchecked((int)(luid >> 32)) };
        if (D3DKMTOpenAdapterFromLuid(ref adapter) != 0) return null;
        int size = Marshal.SizeOf(typeof(AdapterAddress));
        IntPtr buffer = Marshal.AllocHGlobal(size);
        try {
            var query = new Info { handle = adapter.handle, type = 6, buffer = buffer, size = (uint)size }; // KMTQAITYPE_ADAPTERADDRESS
            if (D3DKMTQueryAdapterInfo(ref query) == 0)
                return (AdapterAddress)Marshal.PtrToStructure(buffer, typeof(AdapterAddress));
            return null;
        } finally { Marshal.FreeHGlobal(buffer); D3DKMTCloseAdapter(ref adapter.handle); }
    }

    static void DriverTemperature(Dictionary<string,Value> data,HashSet<string> wanted,ulong? target,HardwareFans.Channels fans) {
        var args=new EnumAdapters();
        if(D3DKMTEnumAdapters2(ref args)!=0 || args.count<1 || args.count>64) return;
        int stride=Marshal.SizeOf(typeof(Adapter));
        uint capacity=args.count;args.adapters=Marshal.AllocHGlobal((int)capacity*stride);
        var perf=new Perf();int size=Marshal.SizeOf(typeof(Perf));var buffer=Marshal.AllocHGlobal(size);
        try {
            if(D3DKMTEnumAdapters2(ref args)!=0 || args.count>capacity)return;
            for(int i=0;i<args.count;i++){
                var dev=(Adapter)Marshal.PtrToStructure(IntPtr.Add(args.adapters,i*stride),typeof(Adapter));
                try {
                    if (target.HasValue && (((ulong)(uint)dev.high << 32) | dev.low) != target.Value) continue;
                    Marshal.StructureToPtr(perf,buffer,false);
                    var query=new Info{handle=dev.handle,type=62,buffer=buffer,size=(uint)size};
                    if(D3DKMTQueryAdapterInfo(ref query)==0){
                        var reading=(Perf)Marshal.PtrToStructure(buffer,typeof(Perf));
                        if(wanted.Contains("gpu_temp"))Put(data,"gpu_temp",reading.tempC10/10.0,"Windows 显卡驱动 · GPU "+i,"GPU 温度");
                        if(wanted.Contains("gpu_frequency") && reading.frequency>0)Put(data,"gpu_frequency",reading.frequency/1000000.0,"Windows 显卡驱动 · GPU "+i,"GPU 频率");
                        if(wanted.Contains("gpu_fan") && reading.rpm>0) {
                            var address=PciAddress(((ulong)(uint)dev.high<<32)|dev.low);
                            string id=address.HasValue?String.Format("pci:{0}.{1}.{2}",address.Value.bus,address.Value.device,address.Value.function):"adapter:"+i;
                            fans.Add("Windows 显卡驱动",id,"GPU "+i,reading.rpm,"gpu_fan");
                        }
                    }
                } finally {if(dev.handle!=0)D3DKMTCloseAdapter(ref dev.handle);}
            }
        } finally {Marshal.FreeHGlobal(buffer);Marshal.FreeHGlobal(args.adapters);}
    }

    static void Nvidia(Dictionary<string,Value> data,bool temp,bool watts,HashSet<string> wanted,ulong? target) {
        AdapterAddress? address = target.HasValue ? PciAddress(target.Value) : null;
        if (target.HasValue && !address.HasValue) return;
        if(nvmlInit_v2()!=0)return;
        try {
            uint count;
            if(nvmlDeviceGetCount_v2(out count)!=0)return;
            var devices = new List<KeyValuePair<uint,IntPtr>>();
            for(uint i=0;i<Math.Min(32U,count);i++){
                IntPtr dev;
                if(nvmlDeviceGetHandleByIndex_v2(i,out dev)!=0)continue;
                if (address.HasValue) {
                    AdapterAddress pci = address.Value;
                    NvPciInfo info;
                    if (nvmlDeviceGetPciInfo_v3(dev,out info) != 0 || info.bus != pci.bus || info.device != pci.device ||
                        !info.busId.EndsWith("." + pci.function.ToString("x"),StringComparison.OrdinalIgnoreCase)) continue;
                }
                devices.Add(new KeyValuePair<uint,IntPtr>(i,dev));
            }
            if (target.HasValue && devices.Count != 1) return;
            foreach (var device in devices) {
                uint value;
                IntPtr dev = device.Value;
                string source="NVIDIA NVML · GPU "+device.Key;
                if(temp && nvmlDeviceGetTemperature(dev,0,out value)==0)Put(data,"gpu_temp",value,source,"GPU 温度");
                if(watts && nvmlDeviceGetPowerUsage(dev,out value)==0)Put(data,"gpu_power",value/1000.0,source,"GPU 板卡功率");
                if(wanted.Contains("gpu_frequency") && nvmlDeviceGetClockInfo(dev,0,out value)==0)Put(data,"gpu_frequency",value,source,"GPU 频率");
                NvMemory memory;
                if(wanted.Contains("gpu_memory") && nvmlDeviceGetMemoryInfo(dev,out memory)==0 && memory.total>0) {
                    var current=data.ContainsKey("gpu_memory") ? data["gpu_memory"] as MemoryValue : null;
                    if(current==null || memory.used>current.used_bytes)
                        data["gpu_memory"]=MemoryValue.FromBytes(memory.used,memory.total,source+" · 专用显存");
                }
            }
        } finally {nvmlShutdown();}
    }

    internal static void Query(string scope,string query,Action<ManagementObject> read) {
        var options=new EnumerationOptions { ReturnImmediately=true,Rewindable=false,Timeout=TimeSpan.FromSeconds(2) };
        using(var search=new ManagementObjectSearcher(new ManagementScope(scope),new ObjectQuery(query),options))
        using(var list=search.Get()) foreach(ManagementObject row in list) using(row) read(row);
    }

    [StructLayout(LayoutKind.Sequential)]
    struct ScreenPoint { public int x,y; }
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct MonitorInfo {
        public uint size;
        public int left,top,right,bottom,workLeft,workTop,workRight,workBottom;
        public uint flags;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=32)] public string device;
    }
    [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
    struct PhysicalMonitor {
        public IntPtr handle;
        [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)]
        public string description;
    }
    [DllImport("user32.dll")] static extern IntPtr MonitorFromPoint(ScreenPoint point,uint flags);
    delegate bool MonitorCallback(IntPtr monitor,IntPtr dc,IntPtr bounds,IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumDisplayMonitors(IntPtr dc,IntPtr bounds,MonitorCallback callback,IntPtr data);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr monitor,ref MonitorInfo info);
    [DllImport("dxva2.dll")] static extern bool GetNumberOfPhysicalMonitorsFromHMONITOR(IntPtr monitor,out uint count);
    [DllImport("dxva2.dll")] static extern bool GetPhysicalMonitorsFromHMONITOR(IntPtr monitor,uint count,[Out] PhysicalMonitor[] devices);
    [DllImport("dxva2.dll")] static extern bool DestroyPhysicalMonitors(uint count,[In] PhysicalMonitor[] devices);
    [DllImport("dxva2.dll")] static extern bool GetMonitorCapabilities(IntPtr monitor,out uint caps,out uint temperatures);
    [DllImport("dxva2.dll")] static extern bool GetMonitorBrightness(IntPtr monitor,out uint min,out uint value,out uint max);

    static IntPtr DisplayMonitor(string device) {
        if (device == null) return MonitorFromPoint(new ScreenPoint(),1);
        IntPtr result = IntPtr.Zero;
        EnumDisplayMonitors(IntPtr.Zero,IntPtr.Zero,(monitor,dc,bounds,context)=>{
            var info = new MonitorInfo { size = (uint)Marshal.SizeOf(typeof(MonitorInfo)) };
            if (!GetMonitorInfo(monitor,ref info) || !String.Equals(info.device,device,StringComparison.OrdinalIgnoreCase)) return true;
            result = monitor;
            return false;
        },IntPtr.Zero);
        return result;
    }

    static void Brightness(Dictionary<string,Value> data,string display,string instance) {
        try {
            Query(@"root\wmi","SELECT InstanceName, CurrentBrightness FROM WmiMonitorBrightness WHERE Active=TRUE",row=>{
                if (display != null && (String.IsNullOrEmpty(instance) ||
                    !String.Equals(Convert.ToString(row["InstanceName"]),instance,StringComparison.OrdinalIgnoreCase) &&
                    !Convert.ToString(row["InstanceName"]).StartsWith(instance+"_",StringComparison.OrdinalIgnoreCase))) return;
                if (row["CurrentBrightness"] is byte && (byte)row["CurrentBrightness"]<=100)
                    Put(data,"brightness",(byte)row["CurrentBrightness"],"Windows WMI · 内置屏幕","亮度");
            });
        } catch(ManagementException) {} catch(UnauthorizedAccessException) {} catch(COMException) {}
        if (data.ContainsKey("brightness")) return;
        var monitor=DisplayMonitor(display);
        uint count;
        if (monitor==IntPtr.Zero || !GetNumberOfPhysicalMonitorsFromHMONITOR(monitor,out count) || count<1 || count>16) return;
        var devices=new PhysicalMonitor[count];
        if (!GetPhysicalMonitorsFromHMONITOR(monitor,count,devices)) return;
        try {
            foreach(var device in devices) {
                uint caps,temperatures,min,value,max;
                if (GetMonitorCapabilities(device.handle,out caps,out temperatures) && (caps&2)!=0 &&
                    GetMonitorBrightness(device.handle,out min,out value,out max) && max>min && value>=min && value<=max) {
                    Put(data,"brightness",Math.Round(100.0*(value-min)/(max-min)),"显示器 · DDC/CI","亮度");
                    break;
                }
            }
        } finally { DestroyPhysicalMonitors(count,devices); }
    }

    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name,uint access,uint share,IntPtr security,uint mode,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool DeviceIoControl(SafeFileHandle disk,uint control,byte[] query,uint querySize,[Out] byte[] result,
                                       uint resultSize,out uint received,IntPtr overlapped);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern uint QueryDosDeviceW(string name,[Out] char[] targets,int capacity);

    static Value DiskTemperature(uint disk) {
        using (var file = CreateFile(@"\\.\PhysicalDrive"+disk,0,3,IntPtr.Zero,3,0,IntPtr.Zero)) {
            if (file.IsInvalid) return null;
            foreach (byte property in new byte[] {52,51}) { // Device, then adapter temperature for this disk.
                var query = new byte[12]; query[0] = property;
                var result = new byte[1024];
                uint received;
                if (!DeviceIoControl(file,0x2d1400,query,(uint)query.Length,result,(uint)result.Length,out received,IntPtr.Zero) || received < 24) continue;
                // STORAGE_TEMPERATURE_DATA_DESCRIPTOR: 24-byte header, 16-byte sensor entries.
                int count = Math.Min((int)BitConverter.ToUInt16(result,12),(int)(received-24)/16);
                Value first=null;
                for (int i=0;i<count;i++) {
                    short temp=BitConverter.ToInt16(result,26+i*16);
                    if(temp<=0 || temp>150)continue;
                    var reading=new Value {value=temp,source="Windows 存储驱动 · 磁盘 "+disk,label="磁盘温度"};
                    if(BitConverter.ToUInt16(result,24+i*16)==0)return reading; // Composite temperature.
                    if(first==null)first=reading;
                }
                if(first!=null)return first;
            }
        }
        return null;
    }

    static Dictionary<uint,Value> DiskTemperatures(bool automatic,uint? selected,Dictionary<string,string> requested) {
        var disks=new HashSet<uint>();
        if(automatic) {
            var names=new char[32768];
            uint length=QueryDosDeviceW(null,names,names.Length);
            foreach(var name in new string(names,0,(int)length).Split('\0')) {
                uint number;
                if(name.StartsWith("PhysicalDrive",StringComparison.OrdinalIgnoreCase) && UInt32.TryParse(name.Substring(13),out number))
                    disks.Add(number);
            }
        }
        if(selected.HasValue)disks.Add(selected.Value);
        if(requested!=null)foreach(var token in requested.Values) {
            uint number;
            if(UInt32.TryParse(token,out number))disks.Add(number);
        }
        var readings=new Dictionary<uint,Value>();
        foreach(var number in disks) {
            var reading=DiskTemperature(number);
            if(reading!=null)readings[number]=reading;
        }
        disks.ExceptWith(readings.Keys);
        bool allMissing=automatic && disks.Count==0 && readings.Count==0;
        if(disks.Count>0 || allMissing) {
            const string scope=@"root\Microsoft\Windows\Storage";
            try { Query(scope,"SELECT Number,ObjectId FROM MSFT_Disk",drive=>{
                if(drive["Number"]==null)return;
                uint number=Convert.ToUInt32(drive["Number"]);
                if(!allMissing && !disks.Contains(number))return;
                string query="ASSOCIATORS OF {"+drive.Path.RelativePath+"} WHERE AssocClass=MSFT_DiskToStorageReliabilityCounter ResultClass=MSFT_StorageReliabilityCounter";
                Query(scope,query,row=>{
                    double temp=Convert.ToDouble(row["Temperature"]);
                    if(temp>0 && temp<=150)readings[number]=new Value {value=temp,source="Windows 存储可靠性 · 磁盘 "+number,label="磁盘温度"};
                });
            }); } catch(ManagementException) {} catch(UnauthorizedAccessException) {} catch(COMException) {}
            disks.ExceptWith(readings.Keys);
        }
        if(disks.Count>0 || allMissing && readings.Count==0) {
            try { HardwareFans.ReadStorageTemperatures(disks,(number,temp,name)=>{
                readings[number]=new Value {value=Math.Round(temp,1),source="LibreHardwareMonitor 内置 · 磁盘 "+number+" · "+name,label="磁盘温度"};
            }); } catch(Exception) {} // SMART may be unavailable behind a storage bridge.
        }
        return readings;
    }

    static Dictionary<string,Dictionary<string,Value>> TaskDevices(Dictionary<string,Dictionary<string,string>> requests,
            Dictionary<ulong,MemoryValue> memory,Dictionary<uint,Value> temperatures) {
        var result=new Dictionary<string,Dictionary<string,Value>>();
        var metrics=new HashSet<string>(new[]{"gpu_temp","gpu_frequency","gpu_memory","gpu_power","disk_temp"});
        var devices=requests.Where(r=>metrics.Contains(r.Key) && r.Value!=null)
            .SelectMany(r=>r.Value.Select(d=>new {metric=r.Key,id=d.Key,number=d.Value}))
            .GroupBy(d=>d.id);
        foreach(var device in devices) {
            var row=new Dictionary<string,Value>();
            var keys=new HashSet<string>(device.Select(d=>d.metric));
            ulong number;
            if(!UInt64.TryParse(device.First().number,out number))continue;
            if(device.Key.StartsWith("gpu:",StringComparison.Ordinal)) {
                if(keys.Contains("gpu_memory")) {
                    var reading=SelectedMemory(memory,number);
                    if(reading!=null){row["gpu_memory"]=reading;keys.Remove("gpu_memory");}
                }
                if(keys.Contains("gpu_temp") || keys.Contains("gpu_frequency"))
                    try {DriverTemperature(row,keys,number,null);} catch(ExternalException) {}
                if(keys.Any(key=>!row.ContainsKey(key)))
                    try {Nvidia(row,keys.Contains("gpu_temp") && !row.ContainsKey("gpu_temp"),keys.Contains("gpu_power"),keys,number);}
                    catch(DllNotFoundException) {} catch(EntryPointNotFoundException) {} catch(BadImageFormatException) {} catch(ExternalException) {}
            } else if(device.Key.StartsWith("disk:",StringComparison.Ordinal) && keys.Contains("disk_temp") && number<=UInt32.MaxValue) {
                Value reading;
                if(temperatures.TryGetValue((uint)number,out reading))row["disk_temp"]=reading;
            }
            foreach(var value in row) {
                if(!result.ContainsKey(value.Key))result[value.Key]=new Dictionary<string,Value>();
                result[value.Key][device.Key]=value.Value;
            }
        }
        return result;
    }

    public static object Read(string options,ulong? gpu=null,uint? disk=null,string display=null,string instance=null,HardwareFans.Preferences preferences=null) {
        var wanted=new HashSet<string>(options.Split(','));
        var data=new Dictionary<string,Value>();
        var fanChannels=new HardwareFans.Channels();
        if(preferences!=null) fanChannels.preferences=preferences;
        var taskDevices=fanChannels.preferences.taskDevices;
        var memory=new Dictionary<ulong,MemoryValue>();
        if(wanted.Contains("gpu_memory") || taskDevices!=null && taskDevices.ContainsKey("gpu_memory")) {
            try {memory=AdapterMemory();} catch(ExternalException) {} catch(EntryPointNotFoundException) {}
            if(wanted.Contains("gpu_memory")) {
                var reading=SelectedMemory(memory,gpu);
                if(reading!=null){data["gpu_memory"]=reading;wanted.Remove("gpu_memory");}
            }
        }
        var temperatures=new Dictionary<uint,Value>();
        Dictionary<string,string> diskTargets=null;
        if(taskDevices!=null)taskDevices.TryGetValue("disk_temp",out diskTargets);
        if(wanted.Contains("disk_temp") || diskTargets!=null) {
            bool automatic=wanted.Contains("disk_temp") && !disk.HasValue;
            temperatures=DiskTemperatures(automatic,disk,diskTargets);
            if(wanted.Contains("disk_temp")) {
                Value reading=null;
                if(disk.HasValue)temperatures.TryGetValue(disk.Value,out reading);
                else reading=temperatures.OrderByDescending(k=>k.Value.value).ThenBy(k=>k.Key).Select(k=>k.Value).FirstOrDefault();
                if(reading!=null)data["disk_temp"]=reading;
                if(reading!=null || disk.HasValue)wanted.Remove("disk_temp");
            }
        }
        bool selectedGpuFan=gpu.HasValue && wanted.Contains("gpu_fan");
        if(wanted.Contains("gpu_temp") || wanted.Contains("gpu_frequency") || wanted.Contains("gpu_fan"))try{DriverTemperature(data,wanted,gpu,fanChannels);}catch(Exception){}
        bool wantGpuTemp=wanted.Contains("gpu_temp") && !data.ContainsKey("gpu_temp");
        if(wantGpuTemp || wanted.Contains("gpu_power") || wanted.Contains("gpu_frequency") || wanted.Contains("gpu_memory"))try{Nvidia(data,wantGpuTemp,wanted.Contains("gpu_power"),wanted,gpu);}catch(Exception){}
        // Sources without a device identity can still provide the automatic readings.
        if (gpu.HasValue) wanted.RemoveWhere(k => k.StartsWith("gpu_",StringComparison.Ordinal));
        if(wanted.Contains("cpu_temp") || wanted.Contains("cpu_power")){
            try {CpuSensors.Collect(wanted.Contains("cpu_temp"),wanted.Contains("cpu_power"),(key,value,source,label)=>Put(data,key,value,source,label));}
            catch(System.IO.IOException){}catch(UnauthorizedAccessException){}catch(System.Security.SecurityException){}catch(ExternalException){}
        }
        foreach(var provider in new[]{"LibreHardwareMonitor","OpenHardwareMonitor"}){
            var missing=new HashSet<string>(wanted.Where(k=>!data.ContainsKey(k)));
            if(missing.Count==0)break;
            var types=new List<string>();
            if(missing.Any(k=>k.EndsWith("_temp")))types.Add("SensorType='Temperature'");
            if(missing.Any(k=>k.EndsWith("_power")))types.Add("SensorType='Power'");
            if(types.Count==0)break;
            try {Query(@"root\"+provider,"SELECT Identifier,Name,SensorType,Value FROM Sensor WHERE "+String.Join(" OR ",types),row=>{
                var id=Convert.ToString(row["Identifier"]).ToLowerInvariant();var name=Convert.ToString(row["Name"]);
                var label=name.ToLowerInvariant();var type=Convert.ToString(row["SensorType"]);if(row["Value"]==null)return;
                double value=Convert.ToDouble(row["Value"],CultureInfo.InvariantCulture);
                if(id.Contains("cpu/") && type=="Temperature" && missing.Contains("cpu_temp") &&
                    (label.Contains("package") || label.Contains("tctl") || label.Contains("tdie") || label.Contains("core")))
                    Put(data,"cpu_temp",value,provider+" · "+name,"CPU 温度");
                if(id.Contains("cpu/") && type=="Power" && missing.Contains("cpu_power") &&
                    (label.Contains("package") || label.Contains("ppt")))
                    Put(data,"cpu_power",value,provider+" · "+name,"CPU 封装功率");
                if(HardwareFans.GpuSensor(id) && type=="Temperature" && missing.Contains("gpu_temp") &&
                    (label.Contains("core") || label=="gpu temperature"))Put(data,"gpu_temp",value,provider+" · "+name,"GPU 温度");
                if(HardwareFans.GpuSensor(id) && type=="Power" && missing.Contains("gpu_power") &&
                    (label.Contains("board") || label.Contains("package") || label.Contains("total")))
                    Put(data,"gpu_power",value,provider+" · "+name,label.Contains("board")?"GPU 板卡功率":"GPU 功率");
            });}catch(ManagementException){}catch(UnauthorizedAccessException){}catch(COMException){}
        }
        if(wanted.Contains("cpu_temp") && !data.ContainsKey("cpu_temp"))
            try {Query(@"root\wmi","SELECT CurrentTemperature FROM MSAcpi_ThermalZoneTemperature",row=>{
                if(row["CurrentTemperature"]!=null)Put(data,"cpu_temp",Convert.ToDouble(row["CurrentTemperature"])/10.0-273.15,"ACPI 热区 · CPU 封装温度未提供","系统温区");
            });}catch(Exception){}
        try{HardwareExtended.Collect(wanted,fanChannels,(key,value,source,label)=>Put(data,key,value,source,label));}catch(Exception){}
        HardwareFans.Collect(wanted,fanChannels);
        var missingFans=new HashSet<string>(wanted.Where(key=>HardwareFans.Labels.ContainsKey(key) && !data.ContainsKey(key)));
        if(wanted.Contains("board_temp")) missingFans.Add("board_temp");
        if (missingFans.Count>0) {
            try {HardwareFans.ReadMissing(missingFans,fanChannels);fanChannels.status["LibreHardwareMonitor 内置"]="查询完成";}
            catch (Exception ex) {fanChannels.status["LibreHardwareMonitor 内置"]=ex.GetBaseException().GetType().Name;}
        }
        var mappedFans=fanChannels.Resolve(selectedGpuFan);
        foreach(var entry in mappedFans) {
            if (!wanted.Contains(entry.Key) && !(selectedGpuFan && entry.Key=="gpu_fan")) continue;
            var best=entry.Value.OrderByDescending(c=>c.value).First();
            data[entry.Key]=new Value {value=best.value,label=HardwareFans.Labels[entry.Key],
                source=best.source+" · "+best.name,channels=entry.Value};
        }
        if(wanted.Contains("brightness"))try{Brightness(data,display,instance);}catch(Exception){}
        if(wanted.Contains("board_temp")) {
            var pin=fanChannels.preferences.boardTemperature;
            var board=fanChannels.temperatures.Values.FirstOrDefault(c=>String.IsNullOrEmpty(pin)?c.role=="board_temp":c.id==pin);
            if(board!=null) Put(data,"board_temp",board.value,board.source+" · "+board.name,"主板温度");
        }
        if(wanted.Contains("fan_diagnostics") || wanted.Contains("board_temp") || taskDevices!=null) {
            var result=data.ToDictionary(pair=>pair.Key,pair=>(object)pair.Value);
            if(taskDevices!=null) result["task_device_readings"]=TaskDevices(taskDevices,memory,temperatures);
            if(wanted.Contains("fan_diagnostics")) result["fan_diagnostics"]=new {providers=fanChannels.status,unmatched=fanChannels.skipped,
                channels=fanChannels.available.Take(96),assignments=mappedFans.SelectMany(pair=>pair.Value).Take(96).ToDictionary(c=>c.id,c=>c.role)};
            if(wanted.Contains("board_temp")) result["board_temperature_channels"]=fanChannels.temperatures.Values.Take(96);
            return result;
        }
        return data;
    }
}
