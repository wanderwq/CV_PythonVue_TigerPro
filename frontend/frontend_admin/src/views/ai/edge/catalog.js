export const steps = [
  { mode:'account', name:'edgeLicenses', label:'套餐与用量', help:'按客户管理套餐，所有子账号共享额度。' },
  { mode:'devices', name:'edgeDevices', label:'我的盒子', help:'从盒子获取注册码，在云端绑定到当前项目。' },
  { mode:'deploy', name:'edgeDeploy', label:'下发应用', help:'按设备分配路数，模型在同一客户账户下去重。' },
  { mode:'tasks', name:'edgeTasks', label:'现场状态', help:'在云端查看最近上报的状态。摄像头、任务和参数请在盒端管理。' }
]
export const fields = [
  ['Hours','训练时长','卡时','Timer'], ['GB','存储空间','GB','Coin'], ['Trained','模型训练个数','个','DataAnalysis'],
  ['Devices','设备数量','台','Monitor'], ['Streams','应用授权','路','Grid'], ['Models','模型授权','个','Box']
]
export const labels = {
  hardwareOK:'实机执行成功',hardwareFail:'实机执行失败',localSync:'同步现场配置',reboot:'重启设备',upgrade:'升级平台',restore:'回退平台',
  probe:'测试连接',watch:'实时预览',editCamera:'修改摄像头',deleteCamera:'删除摄像头',
  rollback:'回滚应用',batch:'批量下发',issue:'生成套餐授权码', activate:'激活授权',terminal:'获取设备注册码',bind:'激活设备',group:'调整分组',
  unbind:'解绑设备',deploy:'下发应用',uninstall:'卸载应用',camera:'添加模拟摄像头',task:'保存任务',
  start:'启动任务',stop:'停止任务',deleteTask:'删除任务',receive:'导入离线包',confirm:'确认离线回执'
}
export const key = a => a.ID + ':' + a.Version
export const makeRequest = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b=>b.toString(16).padStart(2,'0')).join('')
