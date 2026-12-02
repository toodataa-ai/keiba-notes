/* この端末（ブラウザ）を閲覧数に含めるかの表示と切り替え。assets/visitor-counter.js と同じ保存キーを使う。 */
(() => {
  'use strict';
  const KEY='keiba-notes-owner';
  const box=document.getElementById('ownerBox');
  if(!box)return;
  const state=document.getElementById('ownerState'),button=document.getElementById('ownerToggle');
  const read=()=>localStorage.getItem(KEY)==='1';
  function show(){
    try{
      const excluded=read();
      state.textContent=excluded?'この端末：除外中（閲覧数に数えません）':'この端末：カウント中（閲覧数に数えます）';
      button.textContent=excluded?'カウントする':'カウントしない';
      button.hidden=false;
    }catch(_){
      state.textContent='このブラウザは設定を保存できないため、切り替えできません。';
      button.hidden=true;
    }
  }
  button.addEventListener('click',()=>{
    try{
      if(read())localStorage.removeItem(KEY);else localStorage.setItem(KEY,'1');
      show();
    }catch(_){state.textContent='設定を保存できませんでした。';}
  });
  window.addEventListener('storage',show);
  window.addEventListener('pageshow',show);
  show();
})();
