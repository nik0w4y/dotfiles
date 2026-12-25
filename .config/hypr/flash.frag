#version 300 es
// Dim screen with a white edge, screenshot.sh turns it on for a moment.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;
void main() {
    vec4 c = texture(tex, v_texcoord);
    vec2 size = vec2(textureSize(tex, 0));
    vec2 p = min(v_texcoord, 1.0 - v_texcoord) * size;
    float edge = 1.0 - step(4.0, min(p.x, p.y));
    fragColor = vec4(mix(c.rgb * 0.6, vec3(1.0), edge), c.a);
}
