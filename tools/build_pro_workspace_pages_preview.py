#!/usr/bin/env python3
"""Build an isolated additive Pro Workspace preview for GitHub Pages."""
from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

BANNER = """<div id="pro-workspace-preview-banner" role="status" style="
position:sticky;top:0;z-index:99999;padding:9px 14px;text-align:center;
background:#173b63;color:#fff;border-bottom:1px solid #477aa8;
font:600 13px/1.5 system-ui,-apple-system,'Segoe UI',sans-serif">
پیش‌نمایش آزمایشی Pro Workspace — داده‌ها نمایشی هستند؛ این محیط به دیتابیس یا API واقعی متصل نیست.
</div>"""

MOCK_API = r"""
    // Browser-only fixtures. Workspace preview actions never reach a real API.
    const __proWorkspacePreview = {
      watchlists: [{id:'demo-list-1',name:'واچ‌لیست اصلی',description:'فهرست نمایشی',sort_order:0,is_default:true,
        items:[
          {id:'demo-item-1',instrument_key:'IRO1FOLD0001',symbol_snapshot:'فولاد',note:'بررسی ورود پول هوشمند',tags:['فلزات'],position:0},
          {id:'demo-item-2',instrument_key:'IRO1FARS0001',symbol_snapshot:'فارس',note:'رصد مقاومت',tags:['پتروشیمی'],position:1},
          {id:'demo-item-3',instrument_key:'IRO1KHOD0001',symbol_snapshot:'خودرو',note:'پیگیری گزارش ماهانه',tags:['خودرو'],position:2}
        ]}],
      entities: [
        {id:'demo-investor-1',entity_type:'investor',id_scheme:'holder_id',shareholder_id:'102938',stable_entity_key:'investor:holder_id:102938',display_snapshot:'سرمایه‌گذار نمونه الف',folder:'سرمایه‌گذاران اصلی',note:'نمونه نمایشی'},
        {id:'demo-investor-2',entity_type:'investor',id_scheme:'share_id',shareholder_id:'204857',stable_entity_key:'investor:share_id:204857',display_snapshot:'سرمایه‌گذار نمونه ب',folder:'زیرنظر',note:''},
        {id:'demo-company-1',entity_type:'company',instrument_key:'IRO1FOLD0001',stable_entity_key:'company:IRO1FOLD0001',display_snapshot:'فولاد مبارکه اصفهان',folder:'صنایع',note:''},
        {id:'demo-company-2',entity_type:'company',instrument_key:'IRO1FARS0001',stable_entity_key:'company:IRO1FARS0001',display_snapshot:'صنایع پتروشیمی خلیج فارس',folder:'صنایع',note:''}
      ],
      alerts: [
        {id:'demo-alert-1',scope:'entity',scope_id:'demo-investor-1',event_type:'position_change_pct',threshold:{value:5,unit:'percent'},comparison_window:'latest',cooldown_seconds:86400,channels:['in_app'],is_enabled:true},
        {id:'demo-alert-2',scope:'watchlist',scope_id:'demo-list-1',event_type:'daily_move_pct',threshold:{value:3,unit:'percent'},comparison_window:'daily',cooldown_seconds:3600,channels:['in_app'],is_enabled:true}
      ],
      events: [],
      nextId: 10
    };
    const __proPreviewDossier = {
      investor:{id:'holder_id:102938',canonical_name:'سرمایه‌گذار نمونه الف',verification_status:'verified'},
      identity_evidence:{basis:'exact_source_identity',source:'preview_fixture'},
      summary:{confirmed_combined_value_rial:21500000000000,probable_combined_value_rial:4100000000000,positions_missing_price_count:1,confirmed_companies_count:3,probable_companies_count:1,uncertain_candidates_count:0},
      confirmed_positions:[
        {symbol:'فولاد',shares:350000000,ownership_percent_calculated:1.25,price:29850,price_date_jalali:'۱۴۰۵/۰۹/۱۷',holding_value_rial:10447500000000,valuation_status:'valued'},
        {symbol:'فارس',shares:180000000,ownership_percent_calculated:0.72,price:12400,price_date_jalali:'۱۴۰۵/۰۹/۱۷',holding_value_rial:2232000000000,valuation_status:'valued'},
        {symbol:'شپنا',shares:95000000,ownership_percent_calculated:0.41,price:null,price_date_jalali:null,holding_value_rial:null,valuation_status:'missing_price'}
      ],
      probable_positions:[
        {symbol:'کچاد',shares:72000000,ownership_percent_calculated:0.31,price:36700,price_date_jalali:'۱۴۰۵/۰۹/۱۷',holding_value_rial:2642400000000,valuation_status:'valued'}
      ],
      uncertain_candidates:[],history_series:[],sector_affinity:[],historical_summary:{},historical_symbols:[]
    };

    function __proPreviewResponse(path, options = {}) {
      const method = String(options.method || 'GET').toUpperCase();
      const body = options.body ? (typeof options.body === 'string' ? JSON.parse(options.body) : options.body) : {};
      const parts = path.split('?');
      const pathname = parts[0];
      const params = new URLSearchParams(parts[1] || '');
      const makeId = () => 'demo-generated-' + (__proWorkspacePreview.nextId++);
      if (pathname === '/api/v1/workspace/summary') {
        return {watchlists:__proWorkspacePreview.watchlists.length,
          watchlist_symbols:__proWorkspacePreview.watchlists.reduce((n,x)=>n+x.items.length,0),
          followed_entities:__proWorkspacePreview.entities.reduce((a,x)=>(a[x.entity_type]=(a[x.entity_type]||0)+1,a),{})};
      }
      if (pathname === '/api/v1/workspace/watchlists' && method === 'GET') {
        return {watchlists:__proWorkspacePreview.watchlists.map(({items,...x})=>x)};
      }
      if (pathname === '/api/v1/workspace/watchlists' && method === 'POST') {
        const item={id:makeId(),name:String(body.name||'فهرست جدید'),description:body.description||'',sort_order:__proWorkspacePreview.watchlists.length,is_default:false,items:[]};
        __proWorkspacePreview.watchlists.push(item);return {watchlist:item};
      }
      const listDetail=pathname.match(/^\/api\/v1\/workspace\/watchlists\/([^/]+)$/);
      if (listDetail && method === 'GET') {
        const list=__proWorkspacePreview.watchlists.find(x=>x.id===decodeURIComponent(listDetail[1]));
        return list ? {watchlist:{id:list.id,name:list.name,description:list.description,sort_order:list.sort_order,is_default:list.is_default},items:list.items} : {watchlist:null,items:[]};
      }
      if (listDetail && method === 'DELETE') {
        __proWorkspacePreview.watchlists=__proWorkspacePreview.watchlists.filter(x=>x.id!==decodeURIComponent(listDetail[1]));
        return {deleted:true};
      }
      const addItem=pathname.match(/^\/api\/v1\/workspace\/watchlists\/([^/]+)\/symbols$/);
      if (addItem && method === 'POST') {
        const list=__proWorkspacePreview.watchlists.find(x=>x.id===decodeURIComponent(addItem[1]));
        if (!list) return {item:null};
        let item=list.items.find(x=>x.instrument_key===body.instrument_key);
        if (!item) {item={id:makeId(),instrument_key:body.instrument_key,symbol_snapshot:body.symbol,note:body.note||'',tags:[],position:list.items.length};list.items.push(item);}
        else if(body.note!==undefined)item.note=body.note;
        return {item};
      }
      const removeItem=pathname.match(/^\/api\/v1\/workspace\/watchlists\/([^/]+)\/symbols\/(.+)$/);
      if (removeItem && method === 'DELETE') {
        const list=__proWorkspacePreview.watchlists.find(x=>x.id===decodeURIComponent(removeItem[1]));
        if(list)list.items=list.items.filter(x=>x.instrument_key!==decodeURIComponent(removeItem[2]));
        return {deleted:true};
      }
      if (pathname === '/api/v1/workspace/entities' && method === 'GET') {
        const type=params.get('entity_type');
        return {entities:__proWorkspacePreview.entities.filter(x=>!type||x.entity_type===type)};
      }
      if (pathname === '/api/v1/workspace/entities' && method === 'POST') {
        const stable=body.entity_type==='investor'
          ? 'investor:'+body.id_scheme+':'+body.shareholder_id : 'company:'+body.instrument_key;
        let entity=__proWorkspacePreview.entities.find(x=>x.stable_entity_key===stable);
        if(!entity){entity={id:makeId(),entity_type:body.entity_type,id_scheme:body.id_scheme||null,shareholder_id:body.shareholder_id||null,instrument_key:body.instrument_key||null,stable_entity_key:stable,display_snapshot:body.display_name||body.instrument_key,folder:'',note:body.note||''};__proWorkspacePreview.entities.push(entity);}
        return {entity};
      }
      const removeEntity=pathname.match(/^\/api\/v1\/workspace\/entities\/([^/]+)$/);
      if (removeEntity && method === 'DELETE') {
        __proWorkspacePreview.entities=__proWorkspacePreview.entities.filter(x=>x.id!==decodeURIComponent(removeEntity[1]));
        return {deleted:true};
      }
      const dossier=pathname.match(/^\/api\/v1\/workspace\/entities\/([^/]+)\/dossier$/);
      if (dossier && method === 'GET') return JSON.parse(JSON.stringify(__proPreviewDossier));
      if (pathname === '/api/v1/workspace/alerts' && method === 'GET') return {rules:__proWorkspacePreview.alerts};
      if (pathname === '/api/v1/workspace/alerts' && method === 'POST') {
        const rule={...body,id:makeId(),created_at:new Date().toISOString(),last_triggered_at:null};
        __proWorkspacePreview.alerts.push(rule);return {rule};
      }
      if (pathname === '/api/v1/workspace/alert-events' && method === 'GET') {
        return {events:__proWorkspacePreview.events,limit:Number(params.get('limit')||50),offset:Number(params.get('offset')||0)};
      }
      if (pathname.startsWith('/api/v1/stocks/search')) {
        const q=(params.get('q')||'').toLowerCase();
        const values=[{symbol:'فولاد',company_name:'فولاد مبارکه اصفهان',market:'بورس'},{symbol:'فارس',company_name:'صنایع پتروشیمی خلیج فارس',market:'بورس'},{symbol:'خودرو',company_name:'ایران خودرو',market:'بورس'},{symbol:'کچاد',company_name:'معدنی و صنعتی چادرملو',market:'بورس'}];
        return {results:values.filter(x=>!q||x.symbol.toLowerCase().includes(q)||x.company_name.toLowerCase().includes(q))};
      }
      return {};
    }

    async function apiFetch(path, options = {}) {
      if (window.__PRO_WORKSPACE_PREVIEW__ && (path.startsWith('/api/v1/workspace/') || path.startsWith('/api/v1/stocks/search'))) {
        return __proPreviewResponse(path, options);
      }
      const res = await fetch(API_BASE + path, {
        headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
        ...options,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || 'خطای سرور (' + res.status + ')');
      }
      return res.json();
    }
"""

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--main-docs", required=True, type=Path)
    parser.add_argument("--feature-docs", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    for path in (args.main_docs / "index.html", args.feature_docs / "index.html"):
        if not path.is_file():
            raise SystemExit("Missing dashboard entrypoint: " + str(path))

    if args.output.exists():
        shutil.rmtree(args.output)
    args.output.mkdir(parents=True)

    # Preserve the published website root from main.
    shutil.copytree(args.main_docs, args.output, dirs_exist_ok=True)

    # Put a full feature-branch snapshot at a unique preview subpath.
    preview = args.output / "previews" / "pro-watchlist"
    shutil.copytree(args.feature_docs, preview, dirs_exist_ok=True, ignore=shutil.ignore_patterns("CNAME"))
    entry = preview / "index.html"
    html = entry.read_text(encoding="utf-8")

    api_base_pattern = re.compile(r"const API_BASE = .*?;\s*const AUTH_API_BASE_SETTING", re.S)
    html, count = api_base_pattern.subn("window.__PRO_WORKSPACE_PREVIEW__ = true;\n    const API_BASE = '';\n    const AUTH_API_BASE_SETTING", html, count=1)
    if count != 1:
        raise RuntimeError("Could not switch the preview API base to same-origin")

    api_start = html.find("    async function apiFetch(path, options = {}) {")
    api_end_marker = "\n    // --- 2. Persian Formatters ---"
    api_end = html.find(api_end_marker, api_start)
    if api_start < 0 or api_end < 0:
        raise RuntimeError("Could not locate apiFetch replacement boundary")
    html = html[:api_start] + MOCK_API + html[api_end:]

    # Simulate an active Pro entitlement only in the generated preview file.
    tick = chr(96)
    dollar = chr(36)
    live_entitlement = "fetch(" + tick + dollar + "{API_BASE}/api/v1/workspace/summary" + tick + ",{credentials:'include',headers:{Accept:'application/json'}})"
    mock_entitlement = "Promise.resolve({status:200,ok:true,json:async()=>({preview:true})})"
    if html.count(live_entitlement) != 1:
        raise RuntimeError("Could not locate the Pro entitlement request exactly once")
    html = html.replace(live_entitlement, mock_entitlement, 1)

    if html.count("<body>") != 1:
        raise RuntimeError("Could not locate one body opening tag")
    html = html.replace("<body>", "<body>\n" + BANNER, 1)
    entry.write_text(html, encoding="utf-8")

    if (args.output / "index.html").read_bytes() != (args.main_docs / "index.html").read_bytes():
        raise RuntimeError("Root Pages dashboard was modified; refusing to publish")
    built = entry.read_text(encoding="utf-8")
    for token in ("پیش‌نمایش آزمایشی Pro Workspace", "__proPreviewResponse", "window.__PRO_WORKSPACE_PREVIEW__ = true;", "const API_BASE = '';",
                  "function ProIdentityPortfolioPage", "function ProWatchlistPage", "function FollowInvestorStar"):
        if token not in built:
            raise RuntimeError("Preview output is missing required marker: " + token)
    if (preview / "CNAME").exists():
        raise RuntimeError("Nested preview must not include a CNAME file")
    print("Built additive preview: " + str(entry))
    print("Production root copied unchanged from main/docs")

if __name__ == "__main__":
    main()
