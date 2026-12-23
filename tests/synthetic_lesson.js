// UI-only scores. Original 2.0 samples remain unchanged for read-only tests.
module.exports = function syntheticLesson(name) {
  const data = structuredClone(require("./fixtures/scores/"+name+".json"));
  data.model = "satori-3.0";
  for (const [i,o] of data.satori_options.entries()) {
    delete o.components;
    Object.assign(o,{relative_pt:(o.q-data.satori_options[0].q)/17.76328491467708,action_id:o.action_idx*20,radar_v:3,
      teaching_axes:{speed:75,shape:70,win:80-i*10,value:40,safety:35,control:58}});
  }
  return data;
};
