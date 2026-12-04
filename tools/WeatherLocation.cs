using System;
using System.Device.Location;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using Windows.Devices.Geolocation;
using Windows.Security.Authorization.AppCapabilityAccess;

internal static class WeatherLocation {
    internal static object Read() {
        try { return ReadWindowsRuntime(); }
        catch (TypeLoadException) { return ReadLegacy(); }
        catch (COMException error) when ((uint)error.HResult == 0x80040154) { return ReadLegacy(); }
        catch (UnauthorizedAccessException) { return new { status = "permission" }; }
        catch (TimeoutException) { return new { status = "timeout" }; }
        catch (COMException error) when ((uint)error.HResult == 0x800705B4) { return new { status = "timeout" }; }
        catch (COMException) { return new { status = "unavailable" }; }
    }

    // Check existing desktop consent before requesting a position from the Windows provider.
    [MethodImpl(MethodImplOptions.NoInlining)]
    static object ReadWindowsRuntime() {
        var access = AppCapability.Create("location").CheckAccess();
        if (access != AppCapabilityAccessStatus.Allowed)
            return new { status = "permission" };
        var locator = new Geolocator { DesiredAccuracyInMeters = 200 };
        var result = locator.GetGeopositionAsync(TimeSpan.FromSeconds(30), TimeSpan.FromSeconds(12)).GetAwaiter().GetResult();
        var coordinate = result.Coordinate;
        var position = coordinate.Point.Position;
        return RoundedPosition(position.Latitude, position.Longitude, coordinate.Accuracy, coordinate.Timestamp, coordinate.PositionSource.ToString());
    }

    static object ReadLegacy() {
        using (var watcher = new GeoCoordinateWatcher(GeoPositionAccuracy.High)) {
            bool ready = watcher.TryStart(true, TimeSpan.FromSeconds(7));
            if (watcher.Permission == GeoPositionPermission.Denied)
                return new { status = "permission" };
            if (!ready)
                return new { status = "timeout" };
            var fix = watcher.Position;
            GeoCoordinate position = fix.Location;
            if (position == null || position.IsUnknown)
                return new { status = "unavailable" };
            return RoundedPosition(position.Latitude, position.Longitude, position.HorizontalAccuracy, fix.Timestamp, "Legacy");
        }
    }

    static object RoundedPosition(double latitude, double longitude, double accuracy, DateTimeOffset timestamp, string source) {
        return new { status = "ready", latitude = Math.Round(latitude, 3), longitude = Math.Round(longitude, 3),
            accuracy = double.IsNaN(accuracy) || double.IsInfinity(accuracy) ? (double?)null : accuracy,
            ageSeconds = Math.Max(0, (DateTimeOffset.UtcNow - timestamp).TotalSeconds), source };
    }
}
