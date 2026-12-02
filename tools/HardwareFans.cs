using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using LibreHardwareMonitor.Hardware;
using Microsoft.Win32;

internal static class HardwareFans {
    internal static readonly Dictionary<string,string> Labels = new Dictionary<string,string> {
        {"cpu_fan", "CPU 风扇"}, {"gpu_fan", "GPU 风扇"},
        {"board_fan", "主板风扇"}, {"cpu_pump", "CPU 水泵"}
    };

    internal static bool GpuSensor(string id) {
        return id.StartsWith("/gpu",StringComparison.Ordinal) || id.Contains("gpu/");
    }

    internal static string MonitorMetric(string identifier, string name) {
        string id = identifier.ToLowerInvariant();
        string label = name.ToLowerInvariant().Replace('_', ' ').Replace('-', ' ');
        if (label.Contains("pump") || label.Contains("aio") || label.Contains("水泵"))
            return "cpu_pump";
        if (GpuSensor(id) || label.Contains("gpu") || label.Contains("显卡"))
            return "gpu_fan";
        if (id.Contains("cpu/") || label.Contains("cpu") || label.Contains("processor") || label.Contains("处理器"))
            return "cpu_fan";
        if (id.StartsWith("/lpc/", StringComparison.Ordinal) || id.StartsWith("/motherboard/", StringComparison.Ordinal)
            || label.Contains("mainboard") || label.Contains("motherboard") || label.Contains("chipset")
            || label.Contains("chassis") || label.Contains("case fan") || label.Contains("system fan")
            || label.Contains("sys fan") || label.Contains("cha fan") || label.Contains("sysfan") || label.Contains("chafan")
            || Regex.IsMatch(label, @"\b(rear|front|exhaust|intake|system|sys|cha)(?:\s*fan)?\s*\d*\b")
            || label.Contains("主板") || label.Contains("机箱") || label.Contains("系统风扇"))
            return "board_fan";
        return null;
    }

    internal sealed class Channel {
        public string id {get;set;}
        public string name {get;set;}
        public string source {get;set;}
        public double value {get;set;}
        public string role {get;set;}
        public string mapping {get;set;}
        public string controller {get;set;}
        internal bool cooler;
        internal Channel Copy() { return (Channel)MemberwiseClone(); }
    }

    internal sealed class Preferences {
        public Dictionary<string,string> bindings {get;set;}
        public Dictionary<string,string> observed {get;set;}
        public string pinned {get;set;}
        public string boardTemperature {get;set;}
        public Dictionary<string,Dictionary<string,string>> taskDevices {get;set;}
    }

    // One bank per provider: two publishers can expose the very same physical headers.
    internal sealed class Channels {
        readonly Dictionary<string,Dictionary<string,Channel>> banks =
            new Dictionary<string,Dictionary<string,Channel>>();
        internal readonly Dictionary<string,string> status=new Dictionary<string,string>();
        internal readonly List<string> skipped=new List<string>();
        internal readonly List<Channel> available=new List<Channel>();
        internal Preferences preferences=new Preferences();
        internal readonly SortedDictionary<string,Channel> temperatures=new SortedDictionary<string,Channel>(StringComparer.Ordinal);

        internal void AddTemperature(string source,string id,string name,double value,bool host=false) {
            if(String.IsNullOrEmpty(id) || !(value>0 && value<=125)) return;
            string sensor=name.ToLowerInvariant().Trim();
            bool board=Regex.IsMatch(sensor,@"motherboard|mainboard|systin|^system(?:\s*\d+)?$|主板");
            if(!board && !(host || Regex.IsMatch(id,@"^/(lpc|motherboard|superio|ec|asusec|asuswmi)/"))) return;
            temperatures[id]=new Channel {id=id,name=name,source=source,value=value,
                mapping=board?"主板温度标识":"控制器温度测点",role=board?"board_temp":null};
        }

        internal Channel Add(string provider,string identifier,string name,double rpm,string role=null,bool controller=false) {
            if (String.IsNullOrWhiteSpace(identifier) || Double.IsNaN(rpm) || Double.IsInfinity(rpm) || rpm<0 || rpm>100000) return null;
            string id=identifier.ToLowerInvariant();
            if (role==null) {
                role=MonitorMetric(id,name);
                // An LPC path alone establishes the controller, not the header's wiring.
                if (role=="board_fan" && MonitorMetric("",name)==null) role=null;
                if (role==null && !controller && !Regex.IsMatch(id,@"^/(lpc|motherboard|superio|ec|asusec|asuswmi|embeddedcontroller|controller|cooler|nct[^/]*|it8[^/]*)/")) {
                    if(skipped.Count<32) skipped.Add(provider+" · "+id+" · "+name+"（未识别控制器）");
                    return null;
                }
            }
            Dictionary<string,Channel> bank;
            if (!banks.TryGetValue(provider,out bank)) banks[provider]=bank=new Dictionary<string,Channel>();
            return bank[id]=new Channel {id=id,name=name,source=provider,value=Math.Round(rpm,1),role=role,
                                  mapping=role==null?"控制器通道":"传感器标识"};
        }

        static int HeaderIndex(Channel channel) {
            int index;
            return Int32.TryParse(channel.id.Substring(channel.id.LastIndexOf('/')+1),out index)?index:Int32.MaxValue;
        }

        internal Dictionary<string,List<Channel>> Resolve(bool selectedGpu=false) {
            var groups=new Dictionary<string,List<Channel>>();
            available.Clear();
            var bindings=preferences.bindings ?? new Dictionary<string,string>();
            var observed=preferences.observed ?? new Dictionary<string,string>();
            // LHM and OHM may publish the same physical header under the same ID.
            foreach(var byId in banks.Values.SelectMany(bank=>bank.Values).GroupBy(c=>c.id)) {
                var current=byId.OrderByDescending(c=>c.source=="LibreHardwareMonitor 内置")
                    .ThenBy(c=>c.source,StringComparer.Ordinal).First().Copy();
                var named=byId.FirstOrDefault(c=>c.role!=null);
                if(current.role==null && named!=null){current.role=named.role;current.mapping="同一通道标识";}
                available.Add(current);
            }
            available.Sort((a,b)=>String.CompareOrdinal(a.id,b.id));
            var candidates=available.Select(c=>c.Copy()).ToList();
            foreach(var channel in candidates.Where(c=>c.role!="gpu_fan")) {
                var pin=bindings.FirstOrDefault(kv=>kv.Value==channel.id);
                if(pin.Key!=null){channel.role=pin.Key;channel.mapping="手动指定通道";continue;}
                string previous;
                if(channel.role==null && observed.TryGetValue(channel.id,out previous) && Labels.ContainsKey(previous)) {
                    channel.role=previous;channel.mapping="已识别的实测通道";
                }
            }
            foreach(var family in candidates.GroupBy(c=>c.source.Contains("HardwareMonitor")?"HardwareMonitor":c.source)) {
                var unknown=family.Where(c=>c.role==null && c.value>200).OrderByDescending(c=>c.cooler).ThenBy(HeaderIndex)
                    .ThenBy(c=>c.id,StringComparer.Ordinal).ToList();
                if(!bindings.ContainsKey("cpu_fan") && !family.Any(c=>c.role=="cpu_fan") && unknown.Count>0) {
                    var cpu=unknown[0];cpu.role="cpu_fan";cpu.mapping="首个有转速的控制器通道";unknown.RemoveAt(0);
                }
                if(!bindings.ContainsKey("cpu_pump") && !family.Any(c=>c.role=="cpu_pump") && unknown.Count>1) {
                    var pump=unknown.Where(c=>c.value>3000).OrderByDescending(c=>c.value).FirstOrDefault();
                    if(pump!=null){pump.role="cpu_pump";pump.mapping="高速控制器通道推定";unknown.Remove(pump);}
                }
                foreach(var channel in unknown){channel.role="board_fan";channel.mapping="其余有转速的机箱通道";}
            }
            // An explicitly selected raw header remains readable even when it has never spun.
            var selected=(preferences.pinned ?? "").Split('|');
            if(selected.Length==2 && Labels.ContainsKey(selected[0])) {
                var channel=candidates.FirstOrDefault(c=>c.id==selected[1] && c.role==null);
                if(channel!=null){channel.role=selected[0];channel.mapping="指定显示的控制器通道";}
            }
            foreach(string role in Labels.Keys) {
                string binding;bindings.TryGetValue(role,out binding);
                var best=candidates.Where(c=>c.role==role && (binding==null || c.id==binding)
                        && (!selectedGpu || role!="gpu_fan" || c.source=="Windows 显卡驱动"))
                    .GroupBy(c=>c.source.Contains("HardwareMonitor")?"HardwareMonitor":c.source)
                    .OrderByDescending(g=>g.Any(c=>c.value>0)).ThenByDescending(g=>g.Count(c=>c.mapping=="传感器标识"))
                    .ThenByDescending(g=>g.Count()).ThenBy(g=>g.Key,StringComparer.Ordinal)
                    .Select(g=>g.OrderBy(HeaderIndex).ThenBy(c=>c.id,StringComparer.Ordinal).ToList()).FirstOrDefault();
                if (best!=null) groups[role]=best;
            }
            return groups;
        }
    }

    // NVIDIA's public NVAPI entry points, resolved through nvapi_interface.h.
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [DllImport("nvapi64.dll", CallingConvention=CallingConvention.Cdecl, ExactSpelling=true)]
    static extern IntPtr nvapi_QueryInterface(uint id);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int SessionCall();
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int EnumerateCall([Out, MarshalAs(UnmanagedType.LPArray, SizeConst=64)] IntPtr[] handles, out uint count);
    [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
    delegate int TachometerCall(IntPtr handle, ref uint rpm);

    static T NvApi<T>(uint id) where T : class {
        IntPtr address = nvapi_QueryInterface(id);
        return address == IntPtr.Zero ? null : Marshal.GetDelegateForFunctionPointer(address, typeof(T)) as T;
    }

    static void Nvidia(Channels channels) {
        var initialize = NvApi<SessionCall>(0x0150e828);
        var unload = NvApi<SessionCall>(0xd22bdd7e);
        if (initialize == null || unload == null || initialize() != 0)
            return;
        try {
            var enumerate = NvApi<EnumerateCall>(0xe5ac921f);
            var tachometer = NvApi<TachometerCall>(0x5f608315);
            var handles = new IntPtr[64];
            uint count;
            if (enumerate == null || tachometer == null || enumerate(handles, out count) != 0 || count > handles.Length)
                return;
            for (int i = 0; i < count; i++) {
                uint rpm = UInt32.MaxValue;
                if (handles[i] != IntPtr.Zero && tachometer(handles[i], ref rpm) == 0 && rpm != UInt32.MaxValue)
                    channels.Add("NVIDIA NVAPI","nvapi:gpu"+i,"GPU "+(i+1),rpm,"gpu_fan");
            }
        } finally {
            unload();
        }
    }

    static void WindowsTachometers(Channels channels) {
        // CIM_Tachometer.CurrentReading is expressed in RPM.
        HardwareSensors.Query(@"root\cimv2", "SELECT Name,Description,DeviceID,CurrentReading FROM CIM_Tachometer", row => {
            var rpm = row["CurrentReading"];
            if (rpm == null)
                return;
            string name = Convert.ToString(row["Name"]);
            string metric = MonitorMetric("", name + " " + Convert.ToString(row["Description"]) + " " + Convert.ToString(row["DeviceID"]));
            if (metric != null)
                channels.Add("Windows 转速计","cim:"+Convert.ToString(row["DeviceID"]),name,Convert.ToDouble(rpm,CultureInfo.InvariantCulture),metric);
        });
    }

    internal static string AidaMetric(string id) {
        // F* IDs in AIDA64's Cooling Fans table are distinct from D* duty cycles.
        if (Regex.IsMatch(id, @"^FCPU(?:OPT|[0-9]+)?$"))
            return "cpu_fan";
        if (Regex.IsMatch(id, @"^FGPU[0-9]+(?:GPU[0-9]+|MEM|PWM)?$"))
            return "gpu_fan";
        if (Regex.IsMatch(id, @"^F(?:SYS|CHIP|NB|SB|PCH|NFORCE|CHA|FRONT|REAR|VRM|MOS|HAMP|AUX|OPT)[0-9]*$"))
            return "board_fan";
        return null;
    }

    static void Aida64(Channels channels) {
        using (var values = Registry.CurrentUser.OpenSubKey(@"Software\FinalWire\AIDA64\SensorValues")) {
            if (values == null)
                return;
            // The registry can outlive an interrupted monitor process.
            Process[] publishers = Process.GetProcessesByName("aida64");
            foreach (Process publisher in publishers)
                publisher.Dispose();
            if (publishers.Length == 0)
                return;
            foreach (string id in values.GetValueNames()) {
                string metric = AidaMetric(id.ToUpperInvariant());
                if (metric == null)
                    continue;
                string raw = Convert.ToString(values.GetValue(id), CultureInfo.InvariantCulture).Trim();
                if (raw.EndsWith(" RPM", StringComparison.OrdinalIgnoreCase))
                    raw = raw.Substring(0, raw.Length - 4);
                double rpm;
                if (Double.TryParse(raw, NumberStyles.Float, CultureInfo.InvariantCulture, out rpm))
                    channels.Add("AIDA64","aida:"+id,id,rpm,metric);
            }
        }
    }

    static Assembly ResolveFanAssembly(object sender, ResolveEventArgs args) {
        string resource = "FanMonitor." + new AssemblyName(args.Name).Name + ".dll";
        using (var stream = typeof(HardwareFans).Assembly.GetManifestResourceStream(resource)) {
            if (stream == null)
                return null;
            using (var bytes = new MemoryStream()) {
                stream.CopyTo(bytes);
                return Assembly.Load(bytes.ToArray());
            }
        }
    }

    internal static void ReadStorageTemperatures(HashSet<uint> disks,Action<uint,double,string> read) {
        AppDomain.CurrentDomain.AssemblyResolve += ResolveFanAssembly;
        try { ReadStorageHardware(disks,read); }
        finally { AppDomain.CurrentDomain.AssemblyResolve -= ResolveFanAssembly; }
    }

    [MethodImpl(MethodImplOptions.NoInlining)]
    static void ReadStorageHardware(HashSet<uint> disks,Action<uint,double,string> read) {
        var computer=new Computer {IsStorageEnabled=true};
        try {
            computer.Open();
            foreach(var disk in computer.Hardware.OfType<LibreHardwareMonitor.Hardware.Storage.StorageDevice>()) {
                if(disk.Storage==null || disk.Storage.DriveNumber<0)continue;
                uint number=(uint)disk.Storage.DriveNumber;
                if(disks.Count!=0 && !disks.Contains(number))continue;
                try {disk.Update();} catch(IOException) {continue;} catch(UnauthorizedAccessException) {continue;}
                var sensor=disk.Sensors.Where(s=>s.SensorType==SensorType.Temperature && s.Value>0 && s.Value<=150 &&
                    !Regex.IsMatch(s.Name,"critical|warning|threshold|maximum|minimum",RegexOptions.IgnoreCase))
                    .OrderByDescending(s=>s.Name.Equals("Temperature",StringComparison.OrdinalIgnoreCase) ||
                        s.Name.IndexOf("composite",StringComparison.OrdinalIgnoreCase)>=0).ThenBy(s=>s.Index).FirstOrDefault();
                if(sensor!=null)read(number,sensor.Value.Value,sensor.Name);
            }
        } finally {computer.Close();}
    }

    internal static void ReadMissing(HashSet<string> wanted, Channels channels) {
        if (wanted.Count == 0)
            return;
        AppDomain.CurrentDomain.AssemblyResolve += ResolveFanAssembly;
        try { ReadHardware(wanted, channels); }
        finally { AppDomain.CurrentDomain.AssemblyResolve -= ResolveFanAssembly; }
    }

    // Install the embedded-assembly resolver before JIT compilation touches the library.
    [MethodImpl(MethodImplOptions.NoInlining)]
    static void ReadHardware(HashSet<string> wanted, Channels channels) {
        bool host=wanted.Contains("cpu_fan") || wanted.Contains("board_fan") || wanted.Contains("cpu_pump") || wanted.Contains("board_temp");
        var computer = new Computer {
            IsMotherboardEnabled = host, IsControllerEnabled = host,
            IsGpuEnabled = wanted.Contains("gpu_fan")
        };
        try {
            computer.Open();
            foreach (var hardware in computer.Hardware)
                ReadFanSensors(hardware, channels, false, wanted.Contains("board_temp"));
        } finally {
            computer.Close();
        }
    }

    static void ReadFanSensors(IHardware hardware, Channels channels, bool host, bool temperatures) {
        var type=hardware.HardwareType;
        host=host || type==HardwareType.Motherboard || type==HardwareType.SuperIO || type==HardwareType.EmbeddedController ||
             type==HardwareType.Cooler;
        try { hardware.Update(); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        foreach (ISensor sensor in hardware.Sensors) {
            if(temperatures && host && sensor.SensorType==SensorType.Temperature && sensor.Value.HasValue)
                channels.AddTemperature("LibreHardwareMonitor 内置",sensor.Identifier.ToString(),sensor.Name,sensor.Value.Value,true);
            if (sensor.SensorType != SensorType.Fan || !sensor.Value.HasValue)
                continue;
            var fan=channels.Add("LibreHardwareMonitor 内置",sensor.Identifier.ToString(),sensor.Name,sensor.Value.Value,null,host);
            if(fan!=null){fan.controller=hardware.Name;fan.cooler=type==HardwareType.Cooler;}
        }
        foreach (IHardware child in hardware.SubHardware)
            ReadFanSensors(child, channels, host, temperatures);
    }

    internal static void Collect(HashSet<string> wanted, Channels channels) {
        if (!wanted.Any(Labels.ContainsKey))
            return;
        if (wanted.Contains("gpu_fan")) {
            try { Nvidia(channels); }
            catch (DllNotFoundException) { }
            catch (EntryPointNotFoundException) { }
            catch (BadImageFormatException) { }
        }
        try { WindowsTachometers(channels); }
        catch (System.Management.ManagementException) { }
        catch (UnauthorizedAccessException) { }
        catch (COMException) { }
        try { Aida64(channels); }
        catch (System.IO.IOException) { }
        catch (System.Security.SecurityException) { }
        catch (UnauthorizedAccessException) { }
    }
}
