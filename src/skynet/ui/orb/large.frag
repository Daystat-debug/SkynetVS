#version 120
    varying vec2 vUv;

    uniform float uTime;
    uniform float uPhase, uLargeSpin, uLargeCalm;
    uniform float uHybrid;       // 0.0 = Baseline #2, 1.0 = Hybrid #2+#3 (keeps deep volumetric backdrop)
    uniform float uRubyCore;     // 1.0 = Salvation Emerald+Ruby core, 0.0 = pure emerald/classic
    uniform vec3  uCol1;
    uniform vec3  uCol2;
    uniform float uEnergy;
    uniform float uSkynetAmp;
    uniform float uUserAmp;
    uniform float uWakePinch;
    uniform float uWakeBloom;
    uniform float uThinkAmt;
    uniform float uWavePresence; // 0..1 smooth speech wave presence
    uniform float uConfirmAmt;
    uniform float uErrorAmt;
    uniform float uSmall;        // 0.0 hero, 0.5 (56px), 1.0 (38px)

    float hash31(vec3 p) {
      p = fract(p * 0.1031);
      p += dot(p, p.yzx + 33.33);
      return fract((p.x + p.y) * p.z);
    }

    float noise3(vec3 p) {
      vec3 i = floor(p);
      vec3 f = fract(p);
      f = f * f * (3.0 - 2.0 * f);
      float n000 = hash31(i + vec3(0.0, 0.0, 0.0));
      float n100 = hash31(i + vec3(1.0, 0.0, 0.0));
      float n010 = hash31(i + vec3(0.0, 1.0, 0.0));
      float n110 = hash31(i + vec3(1.0, 1.0, 0.0));
      float n001 = hash31(i + vec3(0.0, 0.0, 1.0));
      float n101 = hash31(i + vec3(1.0, 0.0, 1.0));
      float n011 = hash31(i + vec3(0.0, 1.0, 1.0));
      float n111 = hash31(i + vec3(1.0, 1.0, 1.0));
      float nx00 = mix(n000, n100, f.x);
      float nx10 = mix(n010, n110, f.x);
      float nx01 = mix(n001, n101, f.x);
      float nx11 = mix(n011, n111, f.x);
      float nxy0 = mix(nx00, nx10, f.y);
      float nxy1 = mix(nx01, nx11, f.y);
      return mix(nxy0, nxy1, f.z);
    }

    float fbm3(vec3 p) {
      float sum = 0.0;
      float amp = 0.52;
      mat3 rot = mat3(
         0.80,  0.60,  0.00,
        -0.60,  0.80,  0.00,
         0.00,  0.00,  1.00
      );
      for (int i = 0; i < 4; i++) {
        sum += amp * noise3(p);
        p = rot * p * 2.03 + vec3(1.7, 3.1, 2.3);
        amp *= 0.5;
      }
      return sum;
    }

    mat2 rot2(float a) {
      float c = cos(a), s = sin(a);
      return mat2(c, -s, s, c);
    }

    void main() {
      vec2 uv = vUv;
      float d2 = length(uv);

      float breath = sin(uTime * 1.32) * 0.012 * uEnergy;
      float radius = 0.72 * (1.0 + breath + uSkynetAmp * 0.055 + uWakeBloom * 0.042 - uWakePinch * 0.055);

      float auraFalloff = exp(-max(0.0, d2 - radius * 0.85) * 4.5);
      float edgeMask = 1.0 - smoothstep(0.72, 0.96, d2);
      auraFalloff *= edgeMask * edgeMask;
      vec3 auraCol = mix(uCol2, uCol1, 0.55) * auraFalloff * (0.14 * uEnergy + uSkynetAmp * 0.16 + uWakeBloom * 0.14);
      float auraAlpha = clamp(auraFalloff * (0.28 * uEnergy + uSkynetAmp * 0.22 + uWakeBloom * 0.18), 0.0, 0.52);

      vec3 ro = vec3(0.0, 0.0, 2.4);
      vec3 rd = normalize(vec3(uv / radius, -2.4));

      float b = dot(ro, rd);
      float c = dot(ro, ro) - 1.0;
      float disc = b * b - c;

      if (disc < 0.0) {
        gl_FragColor = vec4(auraCol, auraAlpha);
        return;
      }

      float h = sqrt(disc);
      float tNear = -b - h;
      float tFar  = -b + h;

      vec3 hitPos = ro + rd * tNear;
      vec3 N = normalize(hitPos);
      float fresnel = pow(1.0 - max(dot(N, -rd), 0.0), 2.75);

      vec3 accum = vec3(0.0);
      float trans = 1.0;
      const int STEPS = 20;
      float stepLen = (tFar - tNear) / float(STEPS);

      float flowT = uPhase * 0.40;
      float calmFlow = uLargeCalm * 0.40;

      // In Hybrid mode, keep volumetric core rich & deep (slightly darker center only during thinking so 3D links gleam cleanly)
      float hybridGain = mix(1.0, 0.86 - uThinkAmt * 0.18 - uWavePresence * 0.10, uHybrid);
      float rubyAmt = uRubyCore * (1.0 - 0.85 * max(uConfirmAmt, uErrorAmt));

      for (int i = 0; i < STEPS; i++) {
        float t = tNear + (float(i) + 0.5) * stepLen;
        vec3 p = ro + rd * t;
        float pr = length(p);

        vec3 sp = p * (1.0 + uWakePinch * 0.65);
        float twist = uThinkAmt * 2.4 * sp.y + uLargeSpin * 1.1;
        sp.xz = rot2(twist + calmFlow * 0.44) * sp.xz;
        sp.xy = rot2(calmFlow * 0.22 - uThinkAmt * 0.35) * sp.xy;

        vec3 drift = vec3(
          sin(flowT * 0.52) * 0.38,
          -flowT * 0.46 - uLargeSpin * 0.40 * 0.62,
          cos(flowT * 0.42) * 0.38
        );
        float w1 = fbm3(sp * 1.75 + drift);
        float w2 = fbm3(sp * 2.30 + vec3(w1 * 1.32, -w1 * 1.12, w1 * 0.88) - drift * 0.55);

        float ridge = 1.0 - abs(w2 * 2.0 - 1.0);
        ridge = pow(clamp(ridge, 0.0, 1.0), 2.35 - uSmall * 0.45);

        float coreFalloff = exp(-pr * pr * (2.5 + uWakePinch * 3.6 - uSkynetAmp * 0.6));
        float shellMask = 1.0 - smoothstep(0.12, 1.0, pr);

        // Vocal radial resonance inside volumetric core
        float vocalPulse = 0.0;
        if (uSkynetAmp > 0.01) {
          float pwave = 0.5 + 0.5 * sin(pr * 10.5 - uTime * 6.4);
          vocalPulse = pwave * uSkynetAmp * (1.0 - smoothstep(0.16, 1.0, pr)) * 0.48;
        }

        // Baseline #2 internal 3D volumetric wave glow (Hybrid adds crisp silk ribbon over volumetric halo too!)
        float waveHalo = 0.0;
        if (uWavePresence > 0.005) {
          float xNorm = clamp(p.x, -0.92, 0.92);
          float env = pow(max(0.0, cos(xNorm * 1.65)), 1.55);
          float amp = (0.04 + uSkynetAmp * (0.40 + uSmall * 0.14)) * env;
          float wy = sin(p.x * 7.8 + uTime * 7.0) * 0.66 + cos(p.x * 13.4 - uTime * 9.2) * 0.34;
          float dy = abs(p.y - wy * amp);
          float zSlice = exp(-p.z * p.z * 8.5);
          float sharpness = mix(20.0, 11.0, uSmall);
          float weight = mix(1.35, 0.68, uHybrid);
          waveHalo = exp(-dy * sharpness) * zSlice * env * uWavePresence * weight;
        }

        // Thinking orbital aura (stronger in Baseline #2; gentler in Hybrid so crisp 3D links take lead)
        float thinkBands = 0.0;
        if (uThinkAmt > 0.01) {
          float phi = atan(p.z, p.x + 0.0001);
          float plane = exp(-abs(p.y * 5.0 + sin(phi * 2.0 + uPhase * 2.2) * 0.6) * 2.1);
          thinkBands = plane * (1.0 - smoothstep(0.24, 0.96, pr)) * uThinkAmt * mix(0.78, 0.32, uHybrid);
        }

        float listenLift = smoothstep(-0.2, 0.95, p.z) * uUserAmp * 0.20 * shellMask;

        float dens = (ridge * 0.66 * shellMask + coreFalloff * (0.54 + uEnergy * 0.52 + uSkynetAmp * 0.42) + thinkBands * 0.45) * (0.38 + uEnergy * 0.62) * hybridGain;
        dens *= (1.0 - uErrorAmt * 0.44);

        vec3 col = mix(uCol2, uCol1, clamp(ridge * 0.85 + coreFalloff * 0.58 + vocalPulse, 0.0, 1.0));
        col = mix(col, vec3(0.86, 1.0, 0.97), clamp(coreFalloff * (0.30 + uSkynetAmp * 0.42 + uWakePinch * 0.52), 0.0, 0.82));
        vec3 rubyEmission = vec3(0.0);
        if (rubyAmt > 0.005) {
          float rubyFalloff = exp(-pr * pr * 5.0) * (1.0 - smoothstep(0.05, 0.56, pr));
          float rubyHeat = clamp(uSkynetAmp * 0.72 + uUserAmp * 0.45 + uThinkAmt * 0.55 + uWakeBloom * 0.40, 0.0, 1.0);
          vec3 rubyCol = mix(vec3(0.90, 0.15, 0.27), vec3(1.0, 0.38, 0.46), rubyHeat);
          float rubyMix = clamp(rubyFalloff * (1.35 + rubyHeat * 0.25) * rubyAmt, 0.0, 0.98);
          col = mix(col, rubyCol, rubyMix);
          rubyEmission = rubyCol * rubyFalloff * rubyAmt * (0.56 + uEnergy * 0.55 + uSkynetAmp * 0.58 + uUserAmp * 0.32 + uThinkAmt * 0.46);
        }
        if (uConfirmAmt > 0.01) {
          col = mix(col, vec3(1.0, 0.86, 0.54), coreFalloff * 0.48 * uConfirmAmt);
        }

        if (waveHalo > 0.008) {
          vec3 wCol = mix(uCol1, vec3(0.92, 1.0, 0.98), clamp(waveHalo * 0.72, 0.0, 1.0));
          accum += trans * wCol * waveHalo * stepLen * (2.3 + uSmall * 0.8);
        }

        vec3 emission = col * (dens + vocalPulse * 0.52 + thinkBands * 0.75 + listenLift) + rubyEmission;
        accum += trans * emission * stepLen * (1.72 + uSmall * 0.28);
        trans *= exp(-dens * stepLen * 1.38);
      }

      vec3 baseGlass = mix(vec3(0.020, 0.042, 0.056), uCol2 * 0.14, 0.44);
      vec3 finalCol = baseGlass * trans + accum;

      vec3 lightDir = normalize(vec3(-0.55, 0.68, 0.9));
      float spec = pow(max(dot(reflect(-lightDir, N), -rd), 0.0), 32.0);
      finalCol += mix(uCol1, vec3(0.84, 0.98, 0.96), 0.42) * fresnel * (0.28 + uEnergy * 0.22 + uSkynetAmp * 0.20);
      finalCol += vec3(0.82, 0.96, 0.95) * spec * (0.16 + uEnergy * 0.07);

      float edgeAA = 1.0 - smoothstep(radius - 0.020, radius, d2);
      vec3 outCol = mix(auraCol, finalCol, edgeAA);
      float outAlpha = clamp(max(auraAlpha, edgeAA), 0.0, 1.0);
      outCol = outCol / (1.0 + outCol * 0.30);
      gl_FragColor = vec4(outCol, outAlpha);
    }
