"""One exact animated-poster package through real Chromium, official DeepSeek and WaveSpeed."""
import asyncio
from copy import deepcopy
import hashlib
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright
import pytest

from ComfyArt.api import bot_turns, chat_store, mcp_commands, provider_admin, wavespeed
from ComfyArt.bot.local_llm import LocalLlmProvider
from ask_card_pages import read_page, wait_dock
from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_comment_edit import app_url as repository_app
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401

BASE = Path(__file__).resolve().parent
CASE = json.loads((BASE/"CASE.json").read_text())
OUT = Path(os.environ["POSTER_QA_OUT"])
MODE = os.environ["POSTER_MODE"]
SECONDS = int(os.environ.get("POSTER_SECONDS","6"))
assert SECONDS in (4,6)
SKILL, BRIEF = CASE["skill"], CASE["BRIEF"]
MOTION = "暖雾缓慢飘移为主，玻璃瓶身反光微动和标题、副题轻微呼吸为辅。"
OTHER = f"同意 {SECONDS} 秒静音循环，不要推镜、不要品牌蓝、不指定字体。"
SECRETS = [os.environ.get(key) for key in ("WAVESPEED_API_KEY","DEEPSEEK_API_KEY","REPLICATE_API_TOKEN")]
HIDDEN = {"authorization","api_key","x_api_key","token","mcp_token","resume_token_after"}
LOCAL = {"localhost","127.0.0.1","::1"}
ASSET_QUERY = re.compile(r"(https?://[^\s'\"?]+)\?[^\s'\"]+")
TOOL_ROLES = {"generate_image":"still","animate_image":"motion"}
STILL_SIZE = (1536, 2048)
AUTH_MAX = float(os.environ.get("POSTER_CASE_MAX_USD","0"))
MEDIA_RESERVE = float(os.environ.get("POSTER_MEDIA_RESERVE_USD","0"))
PRIOR_PLANNER = float(os.environ.get("POSTER_PRIOR_PLANNER_USD","0"))
PRIOR_MEDIA = float(os.environ.get("POSTER_PRIOR_MEDIA_USD","0"))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def expected_canvas_png(original):
    """Recompute the locked file from independent upstream bytes, without production helpers."""
    width, height = STILL_SIZE
    with Image.open(BytesIO(original)) as source:
        assert source.format == "PNG"
        source.load()
        original_width, original_height = source.size
        assert original_width >= width and original_height >= height, "Do not upscale the upstream still"
        assert abs(original_width * height - width * original_height) * 100 <= width * original_height
        if source.size == STILL_SIZE:
            return original, {"raw": source.size, "scaled": source.size, "final": STILL_SIZE, "crop_px": (0, 0)}
        if width * original_height >= height * original_width:
            scaled_width, scaled_height = width, -(-original_height * width // original_width)
        else:
            scaled_width, scaled_height = -(-original_width * height // original_height), height
        crop = (scaled_width - width, scaled_height - height)
        left, top = crop[0] // 2, crop[1] // 2
        pixels = source.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)
        image = pixels.crop((left, top, left + width, top + height))
        png = BytesIO()
        image.save(png, format="PNG")
        return png.getvalue(), {"raw": source.size, "scaled": pixels.size, "final": image.size, "crop_px": crop}


def portable(value):
    if isinstance(value,dict):
        return {k:portable(v) for k,v in value.items() if str(k).lower().replace("-","_") not in HIDDEN}
    if isinstance(value,(list,tuple)):
        return [portable(v) for v in value]
    if isinstance(value,str):
        for secret in SECRETS:
            if secret:
                value=value.replace(secret,"[redacted]")
        value=ASSET_QUERY.sub(r"\1?[redacted]",value)
        if len(value)>18000:
            return {"bytes":len(value.encode()),"sha256":digest(value.encode())}
    return value


def save(name,value):
    (OUT/name).write_text(json.dumps(portable(value),ensure_ascii=False,indent=2,default=str)+"\n")


def journal(name,value):
    with (OUT/"events.jsonl").open("a") as f:
        f.write(json.dumps({name:portable(value)},ensure_ascii=False,default=str)+"\n")


def wire_body(kwargs):
    p=kwargs.get("json",kwargs.get("data"))
    if isinstance(p,dict):
        return p
    if isinstance(p,(bytes,str)):
        return json.loads(p)
    return {}


def output_path(asset):
    value=urlsplit(asset["src"])
    assert not value.scheme and value.path.endswith("/view")
    return asset["src"]


def wave_task(result):
    data=result.get("data") or {}
    return data.get("id"),data.get("status")


def route_value(args,want):
    return args.get(want, args.get({"ratio":"aspect_ratio","duration":"seconds"}[want]))


def llm_cost(usage):
    prompt,completion=usage.get("prompt_tokens"),usage.get("completion_tokens")
    if type(prompt) is not int or type(completion) is not int:
        return None
    hit=usage.get("prompt_cache_hit_tokens",0)
    if type(hit) is not int or not 0<=hit<=prompt:
        hit=0
    return ((prompt-hit)*.30+hit*.006+completion*1.20)/1_000_000


def approval(modeled_steps,lines):
    """Validate model proposals and the actual two linked prices before an approval can be armed."""
    assert [s["tool"] for s in modeled_steps]==["generate_image","animate_image"]
    assert [row["role"] for row in lines]==["still","motion"]
    still, motion = [s["arguments"] for s in modeled_steps]
    assert modeled_steps[1].get("source_step")==1 and lines[1]["source_step"]==1
    assert still.get("count",1)==1 and not (still.get("refs") or still.get("base"))
    assert route_value(still,"ratio")=="3:4" and route_value(motion,"ratio")=="3:4"
    assert route_value(motion,"duration")==SECONDS and motion.get("loop") is True and motion.get("generate_audio") is False
    assert not any(motion.get(k) for k in ("refs","reference_images","reference_videos","motion_video","speech_audio","first_frame","last_frame","id"))
    assert all(word in still.get("prompt","") for word in ("桐灯","一室暖光"))
    for row in lines:
        assert row["model"] and row["price_source"]=="quote" and row["units"]==1
        assert type(row["usd"]) in (float,int) and math.isfinite(row["usd"]) and row["usd"]>=0
    assert AUTH_MAX>0 and sum(row["usd"] for row in lines)<=AUTH_MAX
    return {row["role"]:row for row in lines}


class LiveAudit:
    def __init__(self, monkeypatch, *, existing_still=None, supplier_origin=None):
        self.quotes=[]
        self.price_http=[]
        self.approved=None
        self.tasks={"still":existing_still["task"]} if existing_still else {}
        self.uploads={}
        self.allowed_cdn={}
        self.originals={"still":dict(existing_still["originals"])} if existing_still else {}
        self.still_receipt=None
        self.still_path=None
        self.still_download_ref=None
        self.expected_still=None
        self.upload_http=[]
        self.usage=[]
        self.llm_cost_usd=PRIOR_PLANNER
        self.unresolved_llm_usd=0.0
        self.tool_results=[]
        self.terminal=[]
        raw_request=aiohttp.ClientSession._request
        raw_init=aiohttp.ClientSession.__init__
        read_original=wavespeed._download
        upload_original=wavespeed._upload
        quote_original=LocalLlmProvider._quote_steps
        tool_original=LocalLlmProvider._mcp_call_tool
        broadcast_original=bot_turns.broadcast

        def trust_proxy(session,*args,**kw):
            kw.setdefault("trust_env",True)
            return raw_init(session,*args,**kw)

        async def observe(session,method,url,*args,**kw):
            parsed=urlsplit(str(url))
            host,path,verb=parsed.hostname,parsed.path,method.upper()
            supplier_is_local=supplier_origin and (parsed.scheme, parsed.netloc)==supplier_origin
            if supplier_origin and host not in LOCAL:
                raise RuntimeError("Archive replay only permits loopback HTTP")
            if host in LOCAL and not supplier_is_local:
                return await raw_request(session,method,url,*args,**kw)
            kw["allow_redirects"]=False
            if str(url) in self.allowed_cdn and verb=="GET":
                res=await raw_request(session,method,url,*args,**kw)
                if res.ok:
                    role=self.allowed_cdn[str(url)]
                    raw=await res.read()
                    name={"still":"still-original.png","motion":"motion-original.mp4"}[role]
                    output=OUT/name
                    if not output.exists():
                        output.write_bytes(raw)
                    item={"file":name,"bytes":len(raw),"sha256":digest(raw),"http":res.status}
                    assert item["sha256"]==digest(output.read_bytes())
                    prior=self.originals.setdefault(role,item)
                    assert item["sha256"]==prior["sha256"]
                    journal("provider_original",{"role":role,**item})
                return res
            if host=="api.deepseek.com" and (verb=="GET" or path.rstrip("/").endswith("/chat/completions") and verb=="POST"):
                if verb=="GET":
                    return await raw_request(session,method,url,*args,**kw)
                body=wire_body(kw)
                assert body.get("model")=="deepseek-flash", "Authorized $2 planning reserve uses the verified DeepSeek Flash rates"
                cap=body.get("max_tokens") if type(body.get("max_tokens")) is int else 8192
                worst=((len(json.dumps(body,ensure_ascii=False).encode())+4096)*.30+cap*1.20)/1_000_000
                media=sum(row["usd"] for row in self.approved.values()) if self.approved else MEDIA_RESERVE
                assert self.llm_cost_usd+self.unresolved_llm_usd+PRIOR_MEDIA+media+worst<=AUTH_MAX, "Combined authorized case ceiling reached"
                self.unresolved_llm_usd+=worst
                res=await raw_request(session,method,url,*args,**kw)
                item={"provider":"DeepSeek","http":res.status,"model":body["model"]}
                if res.ok and "json" in res.content_type:
                    payload=await res.json(content_type=None)
                    usage=payload.get("usage") or {}
                    amount=llm_cost(usage)
                    item.update(id=payload.get("id"),usage=usage,cost_usd=amount)
                    if amount is not None:
                        self.unresolved_llm_usd=max(0.0,self.unresolved_llm_usd-worst)
                        self.llm_cost_usd+=amount
                self.usage.append(item)
                journal("llm_usage",item)
                return res
            if not supplier_is_local and host!="api.wavespeed.ai":
                raise RuntimeError("Unexpected non-local destination in the authorized replay")
            if verb in {"GET","HEAD"}:
                res=await raw_request(session,method,url,*args,**kw)
                if res.ok and path.endswith("/result"):
                    task,status=wave_task(await res.json(content_type=None))
                    journal("provider_poll",{"task_id":task,"status":status,"http":res.status})
                return res
            if verb=="POST" and path=="/api/v3/model/price":
                body=wire_body(kw)
                res=await raw_request(session,method,url,*args,**kw)
                price=wavespeed._official_price_amount(await res.json(content_type=None)) if res.ok else None
                self.price_http.append({"model":body.get("model_id"),"input":body.get("input"),"amount_usd":price,"http":res.status})
                return res
            if verb=="POST" and path=="/api/v3/media/upload/binary":
                if not self.approved or not (existing_still or self.still_receipt) or self.upload_http or (OUT/"motion-attempt.json").exists():
                    raise RuntimeError("No frame upload before the approved still is returned and placed")
                form=kw.get("data")
                assert isinstance(form,aiohttp.FormData)
                [(field, _headers, content)]=form._fields
                assert field["name"]=="file" and digest(content)==self.originals["still"]["placed_sha256"]
                self.upload_http.append(digest(content))
                return await raw_request(session,method,url,*args,**kw)
            if verb!="POST" or not path.startswith("/api/v3/") or not self.approved:
                raise RuntimeError("No WaveSpeed write outside the explicitly approved media package")
            role="motion" if existing_still or (OUT/"still-attempt.json").exists() else "still"
            approved=self.approved[role]
            model=path.removeprefix("/api/v3/")
            assert model==approved["model"]
            body=wire_body(kw)
            assert route_value(body,"ratio")=="3:4"
            if role=="still":
                assert all(body.get(k,1)==1 for k in ("count","n","num_images"))
                assert not any(body.get(k) for k in ("image","images","last_image","video"))
                assert all(word in body.get("prompt","") for word in ("桐灯","一室暖光"))
            else:
                assert (route_value(body,"duration"),body.get("generate_audio"))==(SECONDS,False)
                assert body.get("image") and body["image"]==body.get("last_image")
                assert not any(body.get(k) for k in ("images","reference_images","reference_videos","audio","video"))
                expected=self.originals["still"]["placed_sha256"]
                assert self.upload_http==[expected] and self.uploads.get(body["image"])==expected
            item={"role":role,"model":model,"approved_usd":approved["usd"],"payload":body}
            # Exclusive pre-HTTP latch. Unknown acceptance is never retried.
            with (OUT/f"{role}-attempt.json").open("x") as f:
                json.dump(portable(item),f,ensure_ascii=False,indent=2)
            res=await raw_request(session,method,url,*args,**kw)
            if res.ok:
                task,status=wave_task(await res.json(content_type=None))
                if task:
                    self.tasks[role]=task
                journal("provider_submit",{"role":role,"task_id":task,"status":status,"http":res.status,"model":model})
            else:
                journal("provider_submit",{"role":role,"http":res.status,"model":model,"status":"unknown_or_rejected"})
            return res

        async def download(_session,task,index,url):
            role=next((role for role,t in self.tasks.items() if t==task),None)
            parsed=urlsplit(url)
            assert role and index==0
            if supplier_origin:
                assert (parsed.scheme,parsed.netloc)==supplier_origin
            else:
                assert parsed.scheme=="https"
            self.allowed_cdn[url]=role
            async with aiohttp.ClientSession() as cdn:  # no bearer header goes to the media host
                file=await read_original(cdn,task,index,url)
            import folder_paths
            path=Path(folder_paths.get_output_directory())/file["subfolder"]/file["filename"]
            downloaded=path.read_bytes()
            assert digest(downloaded)==self.originals[role]["sha256"]
            if role=="still":
                assert self.still_download_ref is None and path.suffix==".png"
                self.still_download_ref={k:file[k] for k in ("filename","subfolder","type")}
                self.still_path=path
                self.expected_still,fit=expected_canvas_png((OUT/self.originals[role]["file"]).read_bytes())
                self.originals[role].update(provider_sha256=digest(downloaded),fit=fit,
                                            recomputed_sha256=digest(self.expected_still))
            else:
                self.originals[role].update(placed_sha256=digest(downloaded),placed_filename=file["filename"])
            return file

        async def upload(session,path,data=None,name=None):
            assert self.approved and (existing_still or self.still_receipt) and "motion" not in self.tasks
            frame=data if data is not None else Path(path).read_bytes()
            if not existing_still:
                assert frame==self.still_path.read_bytes()==self.expected_still, "Animation upload differs from the independently recomputed placed still"
            sha=digest(frame)
            assert sha==self.originals["still"]["placed_sha256"]
            delivery=await upload_original(session,path,data,name)
            if self.uploads:
                assert self.uploads=={delivery:sha}, "The last frame must reuse the first frame's single upload"
            else:
                self.uploads[delivery]=sha
                journal("source_upload",{"sha256":sha})
            return delivery

        async def quote(provider,steps,lang,*args,**kw):
            result=await quote_original(provider,steps,lang,*args,**kw)
            if result is not None:
                rows=[{"role":TOOL_ROLES.get(line.key[0],line.key[0]),"text":line.text,"model":line.routed_model,
                       "usd":line.amount,"price_source":line.source,"units":line.units,"source_step":line.source_step}
                      for line in result.lines]
                self.quotes.append({"rows":rows,"steps":deepcopy(steps),"total_usd":result.total,
                                    "state":result.price_state,"currency":result.currency})
                journal("prepared_quote",self.quotes[-1])
            return result

        async def tool(provider,session,endpoint,name,args):
            role=name.rsplit("__",1)[-1]
            if role=="animate_image" and not existing_still:
                assert self.still_receipt and args.get("_approved_source")==self.still_receipt
                assert args.get("id")==self.still_receipt["shape_id"]
            result=await tool_original(provider,session,endpoint,name,args)
            if not existing_still and role=="wait_generation" and args.get("_approved_receipt") is True and self.still_receipt is None:
                self.bind_still_receipt(json.loads(result[0]))
            if role in ("wait_generation","animate_image","generate_image"):
                item={"name":name,"arguments":portable(args),"result":portable(result[0])}
                self.tool_results.append(item)
                journal("mcp",item)
            return result

        def broadcast(event,payload):
            if event=="turn_done":
                self.terminal.append(payload.copy())
            return broadcast_original(event,payload)

        monkeypatch.setattr(aiohttp.ClientSession,"__init__",trust_proxy)
        monkeypatch.setattr(aiohttp.ClientSession,"_request",observe)
        monkeypatch.setattr(wavespeed,"_download",download)
        monkeypatch.setattr(wavespeed,"_upload",upload)
        monkeypatch.setattr(LocalLlmProvider,"_quote_steps",quote)
        monkeypatch.setattr(LocalLlmProvider,"_mcp_call_tool",tool)
        monkeypatch.setattr(bot_turns,"broadcast",broadcast)

    def bind_still_receipt(self,result):
        assert result["status"]=="done"
        [delivery]=result["results"]
        assert delivery["placed"] is True and delivery["generation_succeeded"] is True and delivery["delivered"]==1
        receipt=delivery["placed_output"]
        assert receipt["kind"]=="image" and receipt["asset_id"]
        assert delivery["shapes"]==[receipt["shape_id"]] and delivery["urls"]==[receipt["src"]]
        parsed=urlsplit(output_path(receipt))
        assert not parsed.netloc and not parsed.fragment and parsed.path in ("/api/view","/view")
        assert parse_qs(parsed.query,strict_parsing=True)=={k:[v] for k,v in self.still_download_ref.items()}
        placed=self.still_path.read_bytes()
        assert placed==self.expected_still, "Placed PNG differs from independent recomputation of the upstream still"
        self.originals["still"].update(placed_filename=self.still_download_ref["filename"],placed_sha256=digest(placed))
        self.still_receipt=receipt
        journal("still_lineage",{**self.originals["still"],"receipt":receipt})

    def evidence(self):
        return {"quotes":self.quotes,"price_http":self.price_http,"approved":self.approved,"provider_tasks":self.tasks,
                "source_uploads":list(self.uploads.values()),"upload_http":self.upload_http,
                "still_receipt":self.still_receipt,"originals":self.originals,"llm_usage":self.usage,
                "llm_cost_usd":self.llm_cost_usd,"planner_unknown_reserved_usd":self.unresolved_llm_usd,
                "case_max_usd":AUTH_MAX,"retained_prior_planner_usd":PRIOR_PLANNER,"retained_prior_media_usd":PRIOR_MEDIA,"mcp":self.tool_results,"terminal":self.terminal}


@pytest.fixture
async def real_host(monkeypatch):
    from server import PromptServer
    # Existing real ComfyUI host adapter, with no mock supplier fixture.
    async for url in repository_app.__wrapped__(None,monkeypatch):
        monkeypatch.setattr(PromptServer.instance,"port",urlsplit(url).port)
        yield url


def check_pins():
    actual=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()
    assert actual==[CASE[k] for k in ("head","tree","dist")]
    return dict(zip(("head","tree","dist"),actual))


async def open_composer(p,live_url,ws_forward,monkeypatch):
    browser=await p.chromium.launch(executable_path="/usr/bin/chromium")
    ctx=await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN")
    await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
    await ctx.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
    page=await ctx.new_page()
    await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
    await page.goto(live_url)
    await page.get_by_test_id("rail-skills").click()
    tile=page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
    await tile.scroll_into_view_if_needed()
    await tile.hover()
    await tile.get_by_test_id("skills-card-try").click()
    await page.get_by_test_id("composer-skill-chip").wait_for(timeout=15000)
    assert not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count()
    await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
    await _bind_open_project(page)
    monkeypatch.setattr(mcp_commands,"_open_pages",lambda:dict(mcp_commands._pages))
    return browser,page


def app_settings():
    write_settings(**{
        "bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,"llm_mode":"official","llm_provider":"deepseek",
        "agent-credits-usd":AUTH_MAX if MODE=="live" else 2.0,
        "bot-max-steps":35,"agent-wall-time-min":18,"agent-budget-loop":True,"memory-enabled":False,
        "proactive-memory":False,"proactive-skills":False,"proactive-review":False,
    })


async def test_poster_dry(real_host,ws_forward,monkeypatch):
    assert MODE=="dry" and not any(SECRETS)
    data={"pins":check_pins(),"mode":MODE,"seconds":SECONDS,"brief":BRIEF,"send":0,
          "provider_requests":0,"start":0}
    app_settings()
    actual_send=[]
    async with async_playwright() as p:
        browser,page=await open_composer(p,real_host,ws_forward,monkeypatch)
        try:
            page.on("request",lambda request:actual_send.append(urlsplit(request.url).path)
                    if request.method=="POST" and urlsplit(request.url).path.endswith("/send") else None)
            await page.locator(".ca-composer__input").fill(BRIEF)
            await page.screenshot(path=str(OUT/"dry-frozen-brief.png"))
            assert actual_send==[] and not await page.get_by_test_id("chat-inline-planquote").count()
            assert len(BRIEF)==103
            data["observed"]="Exact built composer opened, frozen brief entered but not sent."
        finally:
            save("dry-evidence.json",data)
            await browser.close()


def kind_of(prompt,labels):
    if re.search(r"画幅|比例|尺寸",prompt) or any(re.search(r"3\s*[:：/]\s*4",x) for x in labels):
        return "ratio"
    if re.search(r"时长|时间|持续.*秒|几秒",prompt) and any(re.search(r"[0-9]\s*秒",label) for label in labels):
        return "duration"
    if re.search(r"动效|动感|动画|时长|循环|动态细节",prompt):
        return "motion"
    if re.search(r"构图|层级|排版|布局|主视觉|标题位置",prompt):
        return "composition"
    raise AssertionError(f"Unrecognized frozen intake topic: {prompt}")


async def answer_question(page):
    question=await wait_dock(page,timeout=115000)
    advanced=question.locator(".ca-q__submit")
    results=[]
    seen=set()
    while True:
        snap=await read_page(question)
        assert snap["block_count"] and all(snap["placeholders"])
        assert snap["selected"]==[0]*snap["block_count"] and not await question.locator(".ca-q__rec").count()
        for i,(prompt,labels) in enumerate(zip(snap["prompts"],snap["labels"],strict=True)):
            role=kind_of(prompt,labels)
            assert role not in seen
            if not seen:
                await question.screenshot(path=str(OUT/"live-question.png"))
            block=question.locator(".ca-q__block").nth(i)
            await block.evaluate("(el) => el.scrollIntoView({block:'nearest'})")
            options=block.locator("button.ca-q__opt")
            plain=labels[:await options.count()]
            picks=[]
            other=block.locator(".ca-q__opt[data-other] input")
            if role=="motion":
                groups=(r"暖雾|雾.*飘|光雾|雾气",r"反光|折射|瓶身.*高光",r"文字.*呼吸|标题.*呼吸|副题.*呼吸")
                for pattern in groups:
                    match=next((j for j,label in enumerate(plain) if re.search(pattern,label) and j not in picks),None)
                    if match is not None:
                        picks.append(match)
                # The free-text answer locks the exact intended motion even when the model labels choices differently.
                multi=(await block.get_attribute("data-multi")) in ("true","1") or len(picks)==3
                if multi:
                    for j in picks:
                        await options.nth(j).click()
                await other.fill(MOTION+" "+OTHER)
                custom=MOTION+" "+OTHER
            else:
                if role=="composition":
                    match_for,custom=r"中轴|仪式感|居中","中轴仪式感：上方标题、正中央香氛瓶、下方副题"
                elif role=="duration":
                    match_for,custom=rf"(?<!\d){SECONDS}\s*秒",f"{SECONDS} 秒静音无缝循环"
                else:
                    match_for,custom=r"3\s*[:：/]\s*4","3:4 竖版小红书封面"
                choice=next((j for j,label in enumerate(plain) if re.search(match_for,label)),None)
                if choice is None:
                    await other.fill(custom)
                else:
                    await options.nth(choice).click()
                    picks=[choice]
                    custom=""
            seen.add(role)
            results.append({"role":role,"question":prompt,"picks":[plain[j] for j in picks],
                            "other":custom,"observed_options":plain})
        if "提交" in await advanced.inner_text():
            assert {"composition","motion","ratio"}<=seen
            break
        previous=await question.locator(".ca-q__prompt").first.text_content()
        await advanced.click()
        await page.wait_for_function("(prev) => document.querySelector('.ca-q__prompt')?.textContent !== prev",arg=previous)
    await question.screenshot(path=str(OUT/"live-question-answered.png"))
    await question.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
    async with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith("/answer")) as action:
        assert "提交" in await advanced.inner_text()
        await advanced.click()
    answered=await action.value
    assert answered.status==202
    return {"selected":results,"answer":answered.request.post_data_json,"http":answered.status}


def asks(chat):
    return [block for msg in chat_store.list_messages(chat) for block in msg.get("blocks",[]) if block.get("type")=="ask"]


async def save_canvas(page,live_url,audit,still_path=None):
    await page.wait_for_function("""() => {
      const types=window.__caEditor.getCurrentPageShapes().map(s=>s.type);
      return types.includes('image') && types.includes('video');
    }""",timeout=90000)
    await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}); }")
    shapes=await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>['video','image'].includes(s.type)).map(s=>{
      const a=window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id,asset:a?.id,kind:s.type,src:a?.props.src,width:a?.props.w,height:a?.props.h};
    })""")
    assert len(shapes)==2
    by_kind={shape["kind"]:shape for shape in shapes}
    assert set(by_kind)=={"image","video"}
    selector=f'[id="{by_kind["video"]["shape"]}"] video.tl-video'
    video=page.locator(selector)
    await video.hover()
    await page.wait_for_function("""s => {
      const v=document.querySelector(s);
      return v?.readyState>=2 && Number.isFinite(v.duration) && v.currentTime>0;
    }""",arg=selector,timeout=25000)
    await video.evaluate("(v) => { v.pause(); v.currentTime=Math.min(v.duration/2, 2); }")
    await page.wait_for_function("""s => {
      const v=document.querySelector(s);
      return v?.readyState>=2 && !v.seeking && v.currentTime>=1.9;
    }""",arg=selector,timeout=8000)
    browser_media=await video.evaluate("""v => ({duration:v.duration,currentTime:v.currentTime,width:v.videoWidth,
      height:v.videoHeight,muted:v.muted,loop:v.loop,readyState:v.readyState})""")
    assert browser_media["muted"] and browser_media["loop"] and abs(browser_media["duration"]-SECONDS)<.35
    await page.screenshot(path=str(OUT/"live-canvas.png"))
    assert set(audit.tasks)==set(audit.originals)=={"still","motion"}
    for kind,role in (("image","still"),("video","motion")):
        shape=by_kind[kind]
        assert audit.originals[role]["placed_filename"] in shape["src"]
        visible=await page.request.get(urljoin(live_url,output_path(shape)))
        assert visible.ok and digest(await visible.body())==audit.originals[role]["placed_sha256"]
    video_calls=[t for t in audit.tool_results if t["name"].rsplit("__",1)[-1]=="animate_image"]
    assert len(video_calls)==1 and video_calls[0]["arguments"]["id"]==by_kind["image"]["shape"]
    with Image.open(still_path or OUT/"still-original.png") as still:
        assert abs(still.width/still.height-.75)<.02
        audit.originals["still"]["pixels"]=[still.width,still.height]
    media=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_entries",
        "stream=codec_type,width,height:format=duration","-of","json",str(OUT/"motion-original.mp4")],text=True))
    [stream]=media["streams"]
    assert stream["codec_type"]=="video" and abs(stream["width"]/stream["height"]-.75)<.02
    assert abs(float(media["format"]["duration"])-SECONDS)<.35
    audit.originals["motion"]["ffprobe"]=media
    audit.originals["motion"]["browser_media"]=browser_media
    return shapes


async def test_poster_live(real_host,ws_forward,monkeypatch):
    assert MODE=="live" and os.environ.get("POSTER_LIVE_AUTHORIZED")=="yes"
    assert 0 < MEDIA_RESERVE <= AUTH_MAX and SECONDS==6
    pins=check_pins()
    assert all(SECRETS[index] for index in (0,1))
    app_settings()
    route=provider_admin.llm_route()
    assert route and route.get("provider")=="deepseek" and route.get("adapter")=="deepseek_official"
    data={"pins":pins,"brief":BRIEF,"seconds":SECONDS,"browser_http":[]}
    def capture(response):
        path=urlsplit(response.url).path
        if response.request.method=="POST" and re.search(r"/(?:send|answer|wavespeed/run|mcp_command_result)$",path):
            data["browser_http"].append({"path":path,"status":response.status,"body":portable(response.request.post_data_json)})
    # Refuse any resume or rerun once this exact pair is attempted, even if the first response is unknown.
    with (OUT/"live-session.json").open("x") as latch:
        json.dump({"pins":pins,"seconds":SECONDS},latch)
    audit=LiveAudit(monkeypatch)
    chat=None
    wallet,_=wavespeed.key_source()
    async with async_playwright() as p:
        browser,page=await open_composer(p,real_host,ws_forward,monkeypatch)
        page.on("response",capture)
        try:
            data["wavespeed_balance_before"]=await wavespeed.fetch_balance(wallet)
            composer=page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith("/send")) as sent:
                await composer.press("Enter")
            send=await sent.value
            chat=urlsplit(send.url).path.split("/")[-2]
            assert send.status==200 and send.request.post_data_json["text"]==BRIEF and send.request.post_data_json.get("refs",[])==[]
            data["initial"]=await answer_question(page)
            quote=page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=120000)
            await quote.screenshot(path=str(OUT/"live-one-quote.png"))
            [pending]=[b for b in asks(chat) if b.get("kind")=="plan_quote" and b.get("status")=="pending"]
            data["visible_card"]=pending
            assert len(audit.quotes)==1 and not audit.tasks and pending["price_state"]=="quote"
            priced=audit.quotes[0]
            assert len(pending["lines"])==2 and priced["currency"]=="USD"
            try:
                candidate=approval(priced["steps"],priced["rows"])
                assert sum(row["usd"] for row in candidate.values())+audit.llm_cost_usd+audit.unresolved_llm_usd<=AUTH_MAX
            except Exception:
                await quote.get_by_test_id("chat-inline-confirm-cancel").click()
                raise
            audit.approved=candidate
            save("approved-package.json",{"ask_id":pending["ask_id"],"quote":priced})
            async with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith(f"/{pending['ask_id']}/answer")) as answer:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            started=await answer.value
            assert started.status==202 and started.request.post_data_json.get("selected")==["start"]
            data["start"]={"http":started.status,"ask_id":pending["ask_id"]}
            for _ in range(1440):
                if audit.terminal:
                    break
                await asyncio.sleep(.75)
            assert audit.terminal, "No terminal event by the generous processing deadline; retain any provider task IDs without retry."
            assert audit.terminal[-1]["status"]=="done", "Turn ended without a completed whole package"
            assert len(asks(chat))==2, "Unexpected extra user card"
            data["canvas"]=await save_canvas(page,real_host,audit)
            reply=await page.request.get(urljoin(real_host,"/comfyart/usage?page=1&page_size=30&include_unknown=1"))
            if reply.ok:
                data["usage_all_for_isolated_session"]=await reply.json()
            data["observed"]=True
        finally:
            try:
                data["wavespeed_balance_after"]=await wavespeed.fetch_balance(wallet)
                if "wavespeed_balance_before" in data:
                    data["wallet_delta_usd"]=data["wavespeed_balance_before"]-data["wavespeed_balance_after"]
            except Exception as error:
                data["wallet_delta_error"]=type(error).__name__
            if chat:
                data["transcript"]=chat_store.list_messages(chat)
            save("live-evidence.json",{**data,**audit.evidence()})
            if not data.get("observed"):
                await page.screenshot(path=str(OUT/"live-diagnostic.png"),timeout=6000)
            await browser.close()
