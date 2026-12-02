"""Release metadata for each Windows distribution of BigFishDockpro."""
import re
from urllib.parse import urlparse,unquote

REPOSITORY='https://github.com/HuoXiaolin/BigFishDockpro'
DEFAULT_SOURCE=REPOSITORY+'/releases/latest'
GITHUB_API='https://api.github.com/repos/HuoXiaolin/BigFishDockpro/releases/latest'
INSTALLER='BigFishDockpro-Setup-x64.exe'
PORTABLE='BigFishDockpro.exe'
PACKAGES={'installer':INSTALLER,'portable':PORTABLE,'portable_dotnet':'BigFishDockpro-Portable-dotNET-x64.exe'}
PACKAGE_LABELS={'installer':'安装版','portable':'便携版','portable_dotnet':'便携版（含 .NET）'}


def https_link(value):
    if not isinstance(value,str):return False
    parsed=urlparse(value)
    return parsed.scheme=='https' and bool(parsed.hostname) and parsed.username is None and parsed.password is None


def sha256_hex(value):
    text=str(value or '').lower().removeprefix('sha256:')
    if text and not re.fullmatch(r'[0-9a-f]{64}',text):
        raise ValueError('发布文件的 SHA-256 格式无效。')
    return text


def release_package(kind, url, digest='', size=None):
    if not https_link(url):
        raise ValueError('更新文件必须使用 HTTPS 地址。')
    if size is not None and (type(size) is not int or size<=0):
        raise ValueError('更新文件的大小无效。')
    return dict(kind=kind,name=PACKAGES[kind],url=url,sha256=sha256_hex(digest),size=size)


def checksums(content):
    result={}
    for line in content.decode('utf-8-sig').splitlines():
        match=re.fullmatch(r'([0-9a-fA-F]{64})[ \t]+\*?([^/\\]+)',line.strip())
        if match and match[2] in PACKAGES.values():
            name, digest=match[2],match[1].lower()
            if name in result and result[name]!=digest:raise ValueError('发布校验清单包含冲突的摘要。')
            result[name]=digest
    return result


def resolve_source(url):
    value=url.strip().rstrip('/')
    aliases=(REPOSITORY,REPOSITORY+'/releases',DEFAULT_SOURCE,GITHUB_API)
    if value.lower() in {item.lower() for item in aliases}:return GITHUB_API,True
    return url,False


def parse_github_release(payload,current,version_tuple):
    if not isinstance(payload,dict):raise ValueError('GitHub 发布信息格式不正确。')
    if payload.get('draft') or payload.get('prerelease'):raise ValueError('更新源未返回正式发布版本。')
    tag=payload.get('tag_name','')
    if not isinstance(tag,str):raise ValueError('GitHub 发布标签格式不正确。')
    version=tag[1:] if tag.startswith(('v','V')) else tag
    newer=version_tuple(version)>version_tuple(current)
    page=payload.get('html_url','')
    parsed=urlparse(page)
    prefix='/HuoXiaolin/BigFishDockpro/releases/tag/'
    if (parsed.scheme!='https' or parsed.netloc.lower()!='github.com' or
            not parsed.path.startswith(prefix) or unquote(parsed.path[len(prefix):])!=tag):
        raise ValueError('发布页面不属于本项目或版本不匹配。')
    by_name={name:kind for kind,name in PACKAGES.items()}
    packages={}
    checksum_url=''
    assets=payload.get('assets',[])
    if not isinstance(assets,list):raise ValueError('GitHub 安装包列表格式不正确。')
    for asset in assets:
        if not isinstance(asset,dict):continue
        name=asset.get('name')
        if not isinstance(name,str) or (name not in by_name and name!='SHA256SUMS.txt'):continue
        if asset.get('state')!='uploaded' or not isinstance(asset.get('size'),int) or asset['size']<=0:continue
        link=asset.get('browser_download_url','');target=urlparse(link)
        expected='/HuoXiaolin/BigFishDockpro/releases/download/'+tag+'/'+name
        if target.scheme=='https' and target.netloc.lower()=='github.com' and unquote(target.path)==expected:
            if name=='SHA256SUMS.txt':checksum_url=link
            else:
                kind=by_name[name]
                packages[kind]=release_package(kind,link,asset.get('digest'),asset['size'])
    selected=packages.get('installer',{}).get('url')
    return {'newer':newer,'version':version,'release_url':selected or page,'page_url':page,
            'packages':packages,'checksum_url':checksum_url,
            'installer_available':bool(selected),'notes':str(payload.get('body') or '')[:4000]}
