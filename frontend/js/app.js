(() => {
 const $=id=>document.getElementById(id);let current=new Date(),busy=false;
 const fmt=v=>v==null?"—":Number(v).toLocaleString("zh-CN",{maximumFractionDigits:2});
 const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
 function showLogin(){$("app-view").classList.add("hidden");$("login-view").classList.remove("hidden");}
 function showApp(){$("login-view").classList.add("hidden");$("app-view").classList.remove("hidden");}
 function notice(m,success=false){$("notice").textContent=m;$("notice").classList.toggle("success",success);$("notice").classList.remove("hidden");}
 async function loadAll(forceRefresh=false){if(busy)return;busy=true;$("refresh").disabled=true;$("notice").classList.add("hidden");try{
  const d=forceRefresh?await CopilotAPI.refresh():await CopilotAPI.usage();const h=await CopilotAPI.history(current.getFullYear(),current.getMonth()+1);const q=d.quota;
  $("remaining").textContent=q?fmt(q.remaining_credits):"不可用";$("used").textContent=q?fmt(q.used_credits):"—";$("included").textContent=q?fmt(q.included_credits):"—";
  $("percent").textContent=q?fmt(q.used_percentage)+"%":"—";$("progress-fill").style.width=q?Math.max(0,Math.min(100,q.used_percentage))+"%":"0%";
  $("plan").textContent=q?.plan??"—";$("account-status").textContent=q?.account_status??"—";$("reset").textContent=q?.reset_date??"—";$("remaining-time").textContent=q?.remaining_time??"—";
  $("billed-total").textContent=fmt(d.billed_credits);$("updated").textContent="最后更新："+new Date(d.updated_at).toLocaleString();$("footer-time").textContent=new Date(d.updated_at).toLocaleTimeString();
  $("models").innerHTML=d.models.length?d.models.map(m=>'<div class="model-row"><div class="model-meta"><span>'+esc(m.name)+'</span><strong>'+fmt(m.billed_credits)+' · '+fmt(m.percentage)+'%</strong></div><div class="bar"><i style="width:'+Math.max(0,Math.min(100,Number(m.percentage)||0))+'%"></i></div></div>').join(""):'<p class="muted">当前没有模型用量记录</p>';
  const days=h.days||[];$("history-month").textContent=h.year+"年"+h.month+"月";const max=Math.max(1,...days.map(x=>Number(x.billed_credits)||0));
  $("history").innerHTML=days.length?days.map(x=>'<div class="history-row"><span>'+esc(x.record_date)+'</span><div class="history-track"><i style="width:'+Math.max(0,Math.min(100,Number(x.billed_credits)/max*100))+'%"></i></div><strong>'+fmt(x.billed_credits)+'</strong></div>').join(""):'<p class="muted">该月份暂无历史记录</p>';
  if(forceRefresh)notice("刷新成功：已重新采集 GitHub 数据并保存每日历史快照。",true);
 }catch(e){if(e.authRequired){showLogin();return;}notice("数据加载失败："+e.message);}finally{busy=false;$("refresh").disabled=false;}}
 $("login-form").addEventListener("submit",async e=>{e.preventDefault();$("login-error").textContent="";const b=e.currentTarget.querySelector("button");b.disabled=true;try{await CopilotAPI.login($("password").value);$("password").value="";showApp();await loadAll();}catch(err){$("login-error").textContent=err.message;}finally{b.disabled=false;}});
 $("refresh").addEventListener("click",()=>loadAll(true));$("logout").addEventListener("click",async()=>{try{await CopilotAPI.logout();}catch{}showLogin();});
 $("prev-month").addEventListener("click",()=>{current=new Date(current.getFullYear(),current.getMonth()-1,1);loadAll();});$("next-month").addEventListener("click",()=>{current=new Date(current.getFullYear(),current.getMonth()+1,1);loadAll();});
 (async()=>{try{await CopilotAPI.refreshCsrf();const me=await CopilotAPI.me();if(me.authenticated){showApp();await loadAll();}else showLogin();}catch{showLogin();}})();
 if("serviceWorker"in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("/service-worker.js").catch(()=>{}));
})();