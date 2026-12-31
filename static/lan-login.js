'use strict';
const form=document.getElementById('join'),input=document.getElementById('code');
form.addEventListener('submit',async event=>{
 event.preventDefault();
 const button=form.querySelector('button'),error=document.getElementById('error');
 button.disabled=true;error.textContent='';
 try{
  const res=await fetch('/api/lan/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({code:input.value})});
  if(res.ok){
   input.value='';
   if((await res.json()).admin)location.replace('#rules/assistant');
   location.reload();return
  }
  error.textContent=(await res.json()).detail||'登录失败，请核对访问码。';
 }catch{error.textContent='连接失败，请检查工作台和网络。'}
 finally{button.disabled=false;input.select()}
});
