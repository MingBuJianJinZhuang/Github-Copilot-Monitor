window.CopilotAPI = (() => {
 let csrfToken = "";
 async function request(path, options={}) {
  const headers = new Headers(options.headers||{});
  if(options.body) headers.set("Content-Type","application/json");
  if(options.method && options.method!=="GET" && csrfToken) headers.set("X-CSRF-Token",csrfToken);
  const response=await fetch(path,{...options,headers,credentials:"same-origin",cache:"no-store"});
  if(response.status===401){const e=new Error("Authentication required");e.authRequired=true;throw e;}
  if(!response.ok){let message="请求失败 ("+response.status+")";try{const b=await response.json();if(b.detail)message=b.detail;}catch{}throw new Error(message);}
  return response.status===204?null:response.json();
 }
 async function refreshCsrf(){const data=await request("/api/auth/csrf");if(!data||!data.csrf_token)throw new Error("无法初始化安全会话，请刷新页面重试");csrfToken=data.csrf_token;}
 async function login(password){await refreshCsrf();const result=await request("/api/auth/login",{method:"POST",body:JSON.stringify({password})});await refreshCsrf();return result;}
 async function logout(){if(!csrfToken)await refreshCsrf();const result=await request("/api/auth/logout",{method:"POST",body:"{}"});csrfToken="";return result;}
 return {request,login,logout,refreshCsrf,me:()=>request("/api/auth/me"),usage:()=>request("/api/usage"),refresh:()=>request("/api/refresh",{method:"POST",body:"{}"}),history:(y,m)=>request("/api/history?year="+y+"&month="+m)};
})();