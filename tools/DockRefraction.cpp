// Rasterize the narrow optical shoulder of a clockwise or counterclockwise
// Dock outline. Coordinates are physical pixels in the source wallpaper.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

namespace {
struct Point { double x, y; };
struct Vertex { Point position, offset; };
struct Image {
    const uint32_t* source;
    uint32_t* output;
    int srcWidth, srcHeight, srcStride, left, top, width, height, stride;
};

// Interpolate independent pairs of 8-bit channels using fixed-point weights.
uint32_t mix(uint32_t a, uint32_t b, unsigned weight) {
    constexpr uint32_t mask = 0x00ff00ff;
    const unsigned other = 256 - weight;
    const uint32_t rb = (((a & mask)*other + (b & mask)*weight + 0x00800080) >> 8) & mask;
    const uint32_t ag = ((((a>>8) & mask)*other + ((b>>8) & mask)*weight + 0x00800080) >> 8) & mask;
    return rb | (ag << 8);
}

void triangle(const Image& image, const Vertex (&v)[3]) {
    const int first = std::max(image.top, int(std::ceil(std::min({v[0].position.y,v[1].position.y,v[2].position.y})-.5)));
    const int last = std::min(image.top+image.height, int(std::ceil(std::max({v[0].position.y,v[1].position.y,v[2].position.y})-.5)));
    for (int y=first; y<last; ++y) {
        const double row = y+.5;
        double xs[2], dx[2], dy[2];
        int hits = 0;
        for (int i=0; i<3; ++i) {
            const auto &a=v[i], &b=v[(i+1)%3];
            if ((a.position.y <= row) == (b.position.y <= row)) continue;
            const double t = (row-a.position.y)/(b.position.y-a.position.y);
            xs[hits] = a.position.x + (b.position.x-a.position.x)*t;
            dx[hits] = a.offset.x + (b.offset.x-a.offset.x)*t;
            dy[hits] = a.offset.y + (b.offset.y-a.offset.y)*t;
            ++hits;
        }
        if (hits != 2 || xs[0] == xs[1]) continue;
        const int l = xs[0] < xs[1] ? 0 : 1, r = 1-l;
        const int x0 = std::max(image.left, int(std::ceil(xs[l]-.5)));
        const int x1 = std::min(image.left+image.width, int(std::ceil(xs[r]-.5)));
        if (x1 <= x0) continue;
        auto* dst = image.output + (y-image.top)*image.stride;
        // Along a flat upper or lower lip the whole span has one vertical
        // displacement. Keep the same bilinear weights and read two scanlines.
        if (dx[l] == 0. && dx[r] == 0. && dy[l] == dy[r]) {
            const double sampleY = y + dy[l];
            if (sampleY < 0. || sampleY >= image.srcHeight-1) continue;
            const int end = std::min(x1,image.srcWidth-1);
            if (end <= x0) continue;
            const int py = int(sampleY);
            const unsigned weight = unsigned((sampleY-py)*256.);
            const auto* row = image.source + py*image.srcStride + x0;
            auto* out = dst + x0-image.left;
            if (weight == 0) {
                std::memcpy(out, row, size_t(end-x0)*sizeof(*out));
            } else {
                for (int i=0; i<end-x0; ++i)
                    out[i]=mix(row[i], row[i+image.srcStride], weight);
            }
            continue;
        }
        const double slopeX=(dx[r]-dx[l])/(xs[r]-xs[l]), slopeY=(dy[r]-dy[l])/(xs[r]-xs[l]);
        double sampleX=x0+dx[l]+(x0+.5-xs[l])*slopeX, sampleY=y+dy[l]+(x0+.5-xs[l])*slopeY;
        for (int x=x0; x<x1; ++x, sampleX+=1.+slopeX, sampleY+=slopeY) {
            if (sampleX < 0. || sampleY < 0. || sampleX >= image.srcWidth-1 || sampleY >= image.srcHeight-1) continue;
            const int px=int(sampleX), py=int(sampleY);
            const unsigned fx=unsigned((sampleX-px)*256.), fy=unsigned((sampleY-py)*256.);
            const auto* a=image.source+py*image.srcStride+px;
            const auto* b=a+image.srcStride;
            dst[x-image.left]=mix(mix(a[0],a[1],fx),mix(b[0],b[1],fx),fy);
        }
    }
}
}

extern "C" __declspec(dllexport) int dock_refract(
    const uint32_t* source, int sw, int sh, int srcStride, uint32_t* output,
    int left, int top, int w, int h, int dstStride, const Point* points, int count,
    double depth, double strength) noexcept {
    if (!source || !output || !points || count<3 || count>8192 || depth<=0. ||
        left<0 || top<0 || w<=0 || h<=0 || w>sw-left || h>sh-top || srcStride<sw || dstStride<w) return 0;
    // Qt may close a path with duplicate points where a straight joint meets
    // an arc. Discard zero-length edges before computing the inward normals.
    try {
        std::vector<Point> p;
        for (int i=0; i<count; ++i)
            if (p.empty() || std::hypot(points[i].x-p.back().x, points[i].y-p.back().y)>.0001) p.push_back(points[i]);
        if (p.size()>1 && std::hypot(p.front().x-p.back().x,p.front().y-p.back().y)<.0001) p.pop_back();
        const size_t n=p.size();
        if (n<3) return 0;
        double area=0.;
        std::vector<Point> edges(n), normals(n);
        for (size_t i=0; i<n; ++i) {
            const auto &a=p[i], &b=p[(i+1)%n];
            const double dx=b.x-a.x, dy=b.y-a.y, length=std::hypot(dx,dy);
            edges[i]={-dy/length, dx/length};
            area+=a.x*b.y-b.x*a.y;
        }
        for (size_t i=0; i<n; ++i) {
            const auto &a=edges[(i+n-1)%n], &b=edges[i];
            const double m=(area<0.?-1.:1.)/std::max(.65,1.+a.x*b.x+a.y*b.y);
            normals[i]={(a.x+b.x)*m,(a.y+b.y)*m};
        }
        const Image image{source,output,sw,sh,srcStride,left,top,w,h,dstStride};
        std::vector<Vertex> outer(n), inner(n);
        for (double fraction : {0., .14, .36, .65, 1.}) {
            const double inset=depth*fraction, offset=depth*.53*strength*std::pow(1.-fraction,1.6);
            for (size_t i=0; i<n; ++i)
                inner[i]={{p[i].x+normals[i].x*inset,p[i].y+normals[i].y*inset},
                          {normals[i].x*offset,normals[i].y*offset}};
            if (fraction>0.) {
                for (size_t i=0, j=n-1; i<n; j=i++) {
                    triangle(image,{outer[j],outer[i],inner[i]});
                    triangle(image,{outer[j],inner[i],inner[j]});
                }
            }
            outer.swap(inner);
        }
        return 1;
    } catch (...) { return 0; }
}

// Populate a caller-owned QPolygonF in one pass. Qt keeps ownership of both
// buffers. The flat icon groups are already cached and never enter this path.
extern "C" __declspec(dllexport) int dock_outline(
    Point* out, int capacity, const Point* corners, int cornerCount,
    double left, double top, double right, double bottom, double r,
    double center, double reach, double peak, int down, int crest) noexcept {
    if (!out || !corners || cornerCount != 64 || r <= 0. || reach <= 0. ||
        capacity < 69 || capacity > 8192 || peak <= .25) return 0;
    const double lo = std::max(std::min(left+r, right-r), center-reach);
    const double hi = std::min(std::max(left+r, right-r), center+reach);
    if (!std::isfinite(hi-lo) || hi-lo > 36000.) return 0;
    const int count = hi > lo ? std::max(4, int(std::ceil((hi-lo)/4.5))) : -1;
    if (capacity != 69 + count + 1) return 0;
    const double freeEdge = down ? bottom : top;
    constexpr double pi = 3.14159265358979323846;
    int index = 0;
    auto add = [&](double x, double y) {
        const double distance = std::abs(y-freeEdge);
        if (std::abs(x-center) < reach && distance < r) {
            const double depth = distance/r;
            const double weight = 1. - depth*depth*(3.-2.*depth);
            const double lift = peak*.5*(1.+std::cos(pi*(x-center)/reach));
            y += weight*(down ? lift : -lift);
        }
        out[index++] = {x,y};
    };
    auto edge = [&](double start, double end, double y, bool bend) {
        if (bend) {
            for (int i=0; i<=count; ++i) {
                const int j = start <= end ? i : count-i;
                add(j==crest ? center : lo + (hi-lo)*j/count, y);
            }
        }
        add(end,y);
    };
    auto corner = [&](int offset, double cx, double cy) {
        for (int i=offset; i<offset+16; ++i)
            add(cx+corners[i].x*r, cy+corners[i].y*r);
    };
    add(left+r, top);
    edge(left+r, right-r, top, !down);
    corner(0, right-r, top+r);
    add(right, bottom-r);
    corner(16, right-r, bottom-r);
    edge(right-r, left+r, bottom, down);
    corner(32, left+r, bottom-r);
    add(left, top+r);
    corner(48, left+r, top+r);
    return index == capacity;
}
