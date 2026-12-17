"""Static EGI pages from the Engine Prime 1.6.1 reference layout.

These pages contain format metadata (table schemas, descriptors, the table
catalog and the fixed standard genre tree), not user track data.  They are
stored compressed so the native exporter can build a DENONDJ2 library without
Engine Prime being installed.  Every page is exactly 16384 bytes.

``layout.json``-like manifest: the concatenated pages are in the same order as
``KEYS`` below.  Dynamic page numbers are patched by the native exporter.
"""
import base64, zlib

KEYS = [('0.egi', 0), ('0.egi', 1), ('0.egi', 2), ('0.egi', 3), ('1.egi', 0), ('1.egi', 2), ('1.egi', 4), ('1.egi', 6), ('1.egi', 8), ('1.egi', 10), ('1.egi', 12), ('1.egi', 14), ('1.egi', 16), ('1.egi', 18), ('1.egi', 20), ('1.egi', 22), ('1.egi', 24), ('1.egi', 61), ('1.egi', 62), ('1.egi', 63), ('1.egi', 65), ('1.egi', 67), ('2.egi', 0), ('2.egi', 1), ('2.egi', 4), ('2.egi', 7), ('2.egi', 10), ('2.egi', 13), ('2.egi', 16), ('2.egi', 19), ('2.egi', 22), ('2.egi', 25), ('2.egi', 28), ('2.egi', 31), ('2.egi', 34), ('2.egi', 37), ('2.egi', 40), ('2.egi', 43), ('2.egi', 46), ('2.egi', 49), ('2.egi', 52), ('2.egi', 55), ('2.egi', 58), ('2.egi', 61), ('2.egi', 64), ('2.egi', 67), ('2.egi', 70), ('2.egi', 73), ('2.egi', 76), ('2.egi', 79), ('2.egi', 82), ('2.egi', 85), ('2.egi', 88), ('2.egi', 91), ('2.egi', 94), ('2.egi', 97), ('2.egi', 100), ('2.egi', 103), ('2.egi', 106), ('2.egi', 109), ('2.egi', 112), ('2.egi', 113), ('2.egi', 114), ('3.egi', 0)]
_BLOB = (
    'eNrt3V1sJVd9APCx1/uVJckGEhISAk7CN1mSkOxCoU2zX84uWe9ubQONWnVje722N/6KrzdRWokEEAIekFJRqa+JoH0oL0ABCSSk'
    'RlWlij7RVmpfKX3oUxVE1VbqQzrn3Ln2eH0/5swl3F3y+0V3Zry5/5kzZ87Mnbl/n+PDh7NsOBvKsscOZq+/kHU1N7/42dX1pzv+'
    '/5E4HcrXt7vje3aVlk+Wltez3m7MAAAAAAAAAAAAAAAAAAAA4DfTcOiR/1hciH3zh7u8928euyvLnsqylx7+eJy3vPbUq5/78QtZ'
    'dij7ySM/fP3y19QqAAAAAAAAAAAAAAAAAAAApHm4eAEAAAAAAAAAAAAAAAAAAADXhjAOwEg2tPnzzXF69MyxC+OTU9mZk+GnvW3i'
    'birm4f8NJWyvtObd7eOGs9F8ej4v1f646hAxOTGVPTqcPZVlT939F3uG4ruaDn7/uwcP5fPfyV/3FGXZFX4+9fm4/te+992D4efn'
    'P/uF+POp733pqz9+oRnXWvOlP38x/r/H/uH/dn0gn38kf73zqrLs2Sz91LEzxbZf+n5z3eX4d4Uy5a+3luol/Hso+7eL91849oVt'
    '+/6VHzTLEtb8J19ulvvbP2i+d+vYtKuXT5/9vbgH7evlY/n8D/LXh2vUS2vN7eqlTXuZmOrRXt5SzPektpetNVdtL3lE9/Zyfz7/'
    'RP4aTa2XYs0J7SWP6N5e7s7nN+avW1LbS7HmhPaSR3RvL0fy+e/nrw/VqJdu7WVnvRw7P96jXt6dz99WvFLqpbXmKvVSlGVqokdZ'
    'yvuSVJZizZ3KsvM8Oj4+3uM8emsx3594HpXWXPE8ChHdz6NQJ4/lr3sT20trzdXPoxDR/RjdGeuz+bmUcoxaa65+HoWI7ufRx/P5'
    'H+Wv+2vUS9p5dOLoiR71cm8R+/bEemmtufp5dKLnte6+fB7O69tTy9LjWrfzPBo72+s8ensxP5B4HpXWXPE8ChHdz6OP5vNQb+9L'
    'bC+tNVc/j0JE92P03nweXu9IPEatNVc/j0JE9/Pot/P55fz1YI16qXoeFWU53+ueIdwnn8tf708ty/nq9wzNsjx+diJWSeeyhPu5'
    'jxXnUkpZWmvuVJad51Ee0eM8uqGY7048j0pr7nke7dmM6N5231mU52Bi222tuXrbDRHd2+7hfP7p/PXB9GOU2HZbEZ+enIhRO8sS'
    'no2W89dDNcvSWnPv9nL67Ni5ifGjU6fPnc1/2lds6+WXvxnL9OKP8s+4fP4/B1ZGHi7KUlRhdCj7ySM/fP3y105d1RJee+rVz5XX'
    'XI5pGcr3eF/xaXBDXPUTJ5+8MHn8VPYfWTj+L/70/Mj/vtBcV9i/r/wwv28tYj/aoay7irKGn2+amjrT2m5rzTe1LsBX2VkvZ46d'
    '6XEe3VF6Tko5j0prrvh5FCK6X+tCOzldfA6ktJfWmqt/HoWI7uf0+4vn17sSz+nWmquf0yGi+zn9yXw+n78eqFEvafd14yd7fU6H'
    'e4WwjjsT66W15ir3UkVZJo9fOD05drpz29232e7T2m5pzW3bbvuy5Htwbuu7p6vtKea7apSlueZv9SzLzVsRk1NZ57IMb16bapQl'
    'X/Nf/eu3Eupl6vRU8xC1LctIqUypZWmuuXq9PNHjWndr6d4hrSxPJF7rQkT3a104l8Nn0n2J53RrzdWvdSGi+zl9V1FfN6ee08Wa'
    'q1/rQkT3a91v5fPp+JmcXi9p17rzx473qJfR4nnt1sR6aa25+nPj+alTPdruwdI1L6XtltZcse2GiO5tNzwXjeWv9yQeo9aaq7fd'
    'ENH9GLWeF29MPUbFmqu33RDRve2G73YvFvuTWi9pbXfiyV7PJPcUz9K3JdZLa83Vv3+ZmjjboyzvKb6ruyOxLK01Vz9GU1O9cjbh'
    'O+ZH8te7Eo9Ra83Vn6dbN+6dy/LB4tno7uSynKlRlu5tN9TJRHFvl1qW7m0XAAAAAAAAAAD4TXD4cOgtMaQiAAAAAAAAAAAAAAAA'
    'AAAAYKCaff/Lf5sq/sWxC43nG8sbbf/u0VBpPpS4pdbr74eaf1NpXzacHYh/MRQAAAAAAAAAAAAAAAAAAADezNr1/586PXXmZDEC'
    'wE67ivlwltb/f7gU85L+/wAAAAAAAAAAAAAAAAAAAFDSrv//+Mnxcx27/2/21t+VpfX/31WKeSzT/x8AAAAAAAAAAAAAAAAAAAC2'
    'tOv/f3py7PSZk51GANhbzEeytP7/I6WYxzL9/wEAAAAAAAAAAAAAAAAAAGDL1f3/Hz87cWF8cqro/L+3TcT+Yr47S+v/v7sUc7CY'
    '6/8PAAAAAAAAAAAAAAAAAAAAwdX9/49OTPXo/3+gmO/J0vr/7ynFvFYs6/8PAAAAAAAAAAAAAAAAAAAAwY7+/2eO9ej/f2Mx35ul'
    '9f/fW4p5eai5rP8/AAAAAAAAAAAAAAAAAAAABFf3/z8/dapH//+bi/m+LK3//75SzEu79P8HAAAAAAAAAAAAAAAAAACALVf3/z8+'
    'Pt6j//8txXx/ltb/f38p5mAx1/8fAAAAAAAAAAAAAAAAAAAAgqv7/49PPtGj///bivkNWVr//xtKMQv5K2xP/38AAAAAAAAAAAAA'
    'AAAAAAAIru7/P3Z2vEf//9uK+YEsrf//gVLMvuEsrlv/fwAAAAAAAAAAAAAAAAAAAAiu7v9/5tiZHv3/by/mb8nS+v+/pRRzsJjr'
    '/w8AAAAAAAAAAAAAAAAAAABbfjdr9sf/SPZoPl3J5rL5/LWerWVX8p+ezpcb+dJS/q+z+U9L2Ze++uMXsh0/P7ptPIDW8tH8PYvZ'
    'xWw0+1Q2nf1x/t9i/JfZ/KeV/FU1+nxRlvbRR7pGr+exy/lerGQbMeb5z35hd3hP522u5hGN/N1hSxsxcjF/bd/fTttcihHr+fsn'
    '8vWEiPI2e0dNx+0+m//0dM+o5Wwmf29zz2azhXy+WorqtH/PxtrbyPdnOt/ixRi/FMvZ+4gci+9YyqehXufy7YWShnqqUjshupH/'
    'F/ZzvU3tdNrmXKyVp/N20GqT7Vpk5+iZfFsz2aV4VBfz5ZT9Xcy3MhpLvpLvcyhDq+RVtr2UbzOcT+vFnrff9vu6Rjeyz3etndX8'
    'v43s+aKUjfjfziPSKXo9f+9Gfn6t5nUbtjWXULfH8+3NxFY0F8+t5diGq57dx/N3LxVn2VLykTmet/fpeAaEbY5m48XRna1Y8oW4'
    'leYR6XyWd45ejdeVRo1WEaJDLTWvMKEUo9njcT4f/206OXoin6/Ff+11TTwez91WCxndvEZ1v9JsjwrbqHKlOR7b70y+lcvxSHW6'
    'VnSPPpSdKq7HaS1zNbbGi/l5sR7rqHV8qtXSarzObOTvfr4U22t/r8T23Gub7aNPxGM5m5d5NN/j5lV2tc3+HukRnVLiE/HcfTp7'
    'Lp8/W/qE3Irvvs3mdXkhnn1zRWyvtnQitt3ZeP6klHQ9bm15cz9ni8/oanXbvAcYza+0W1fJqm1pK3oyL2s4Ko22R6ZT9JVYN414'
    'jV6Krbh69MlY1lBPZ4pzPuU6dTJubzbW0mqMS6m1k/HYNqOWu7SOTtFX4vvK52/19rwVPRX3oNq9TSvqYq1WMhbreiPfv7Eadwpj'
    'sW2UPwnCGVz1s7AVfWjzilwneimeVXOJV9qxGDPXs4Ue6RDdvCPrdD53jmrVcDN++/FtH/V4cY8xl3RHv/2zNfW6/Hj+3uniuryQ'
    'fF1+PF4t1uKdzmw8omuVSrwaz73tn9FVW2I5ejn5qv54vNqtxGfA6tfnU8WzxGit9tuKni3ab9pn/an4yfBsLO3W59DO+6kjHaLD'
    'MWlepdYqt9+ta1pKSzwV370ar1KLyXedp+O95mL8jO9WS0e6RG+/GvY+rqfjPfLGjmfo0eKJ4dT3epW4ffREhZbYKbr7kWl9z/Dh'
    'zStTlStLK2qhQyt4tENU80xZiqV7uri27LwXbx99pnjWX6n1ZHomfjqOFe1hrrg3r/rdyHi8N16MNdr6vqF33W6dXSm1tPVkFiJT'
    'vwM6W5RwtXjv6OanXUr0s/H6fTTxCfVsxe/CjnSMfi5udT5uvVpttaI+W9yTdypxp22uxvvETp837aPO5e9oXlkaCSU9Fz/XQnvv'
    '/gzdaZvhMyrEp2zz/Oaxv1zj+8RmdCPepZ1P/iapecU7tNn+0u6mm9EPlK5K7a8VR7pE16mt9eL7hfX4PVHKfWGIfq74dqX8vV+1'
    '7/rOx71r1vBym6fDRztGLebvD/U6k/xt1vm4l/PF9bCxed5v3ZN0jw5PWrPxLu9iPIPS2lYreq4UXX3bzVax9f6Ue/BWdKfvVdtH'
    'TeRPw8e6tKlOUdM1WuJEcTXrVbedthmuw+H76rmkbc4VT751rhUh+tnYgqZrfDs5ke/p8/EKt1y0g8mEp/5WG2h+XzERrzdLCbXV'
    'agEptTVZfJs6Xevbusnic3Y9tozV5OiFeK3ZiO049V5mstjXTtmTTttcittsZqbS97cVvXWsqn8DPFnczWzE557R4npXNYvSaklp'
    'Z/tk8Z1meEY7XvnOYCtqI17PW8+hveo2RLU+31dKtVTls24ylmw23k1UzxJNxqtS87ui9GeryfxYNt/busu8lHCXOZmf68v59hc2'
    'v2Xb2uMq2y5HP9+xNbSPniqedFdrnbflb9cOtX1G7HakytHVrzRTxRPsao/n2E7RzWePR7IHa3ybMxVb8WJ8Ykt/apoq7mlm43P/'
    'zmfLzttcjFfWpZrbLH9DsVDpefYzsU7CuhfaRrUv6XRem7PF5/tSkfOp/qk1vZmtr/N5uxW9ViPXP10r1z/dV65/ulbWvhxV/eo9'
    'XSvXP91Xrn+mr1z/TK1c/0xfuf6ZvnL9M0Wuf6ZWrn+mr1z/TKVc/0wp15/+dDRT5PrXauX6Z/vK9c/2leufvSrXn/YJOdtXrn+2'
    'r1z/bJts/XzlXH+76OrfGcxeleuv9nw3WyvXP9tXrn92M9e/UCPXP9tXrn+2Vq5/tq9c/8VSrj89p3SxVq7/Yl+5/oulXP9y5Vz/'
    'xVq5/ot95fovbsv1zyTm+reiGzVy/Rf7yvXPbeb6l2rk+uf6yvXP9ZXrn9vM1i/UyPVvRW8k5Prn+sr1X9rM9de5U7jUV67/0mau'
    'v5/oern+S33l+i/VyvVfqpXrn6+V65/vK9c/31euf75Wrn9+W65/PTHXP99Xrn++Vq5/YTPXX6f9LvSV618o5fqXk3P9C8WT9EJS'
    'rn+hVq5/oa9c/2Jfuf7FWrn+xY7Z+rUKuf7O0VVa4mKtXP/lzVz/pYQry+Vauf7LfeX6l/rK9S/FT8dLNXP9y7Vy/cu1cv3LfeX6'
    'V3bk+lO+hV3ZlutPfUJd6SvXv1Jk7aeTcv2tqOdq5fpXauX6V2vl+lf7yvWv1sr1r/WV618r5frTv0laK3L9l2rl+teKXP+lWrn+'
    'tVq5/rXNXP98jQzcWinXP5Oc61+rletf6yvXv9Yh179eKd++1leuf61Drr/qtlu5/vUauf61Wrn+9fxpeCY5179eK9e/3leuf71W'
    'rn+9r1z/el+5/vUduf6Up/71bbn+9cRc/3qtXH+jr1x/o69cf6OvXH+jVq6/sZmtr7e/rej1Grn+Rl+5/katXH+jlOuvfmfQqJXr'
    'b+zI9ad8+9qoletv9JXrb/SV62+0yfWntIZ+cv0bfeX6N7bl+hcTc/0btXL9G33l+jf6yvVv9JXr36iV69/oK9e/sZnrX0jI9T/b'
    'I9ffq+9/8J9d+ov38zsB+v8Prv//WIeolXjXPXdVLqe5b9szf7uMInCNjCIwXdx3dOvfZAwCYxBcW2MQjCVEr3a8AhnJoMpvN4x1'
    'jF6JLWu5+IZousjdHU+q63rjIazHjFijqK/1pOuW0RSMpmA0BaMpGE3BaApGUzCagtEU3tjRFMY6jHDQeiqr9m2BMRneuDEZxjpG'
    'rcd9nY/3RivbPjOrHiEjOxjZwcgORnYwsoORHYzscL2O7DDWcWyGpfhbG9XuEIwPsX2EB+NDGB/iehgfYqxj9Eqs69adRp1872/u'
    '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'
)
_DATA = zlib.decompress(base64.b64decode(_BLOB))
PAGE_SIZE = 16384
PAGES = {}
for _index, (_file, _page) in enumerate(KEYS):
    PAGES.setdefault(_file, {})[_page] = _DATA[_index * PAGE_SIZE:(_index + 1) * PAGE_SIZE]
if len(_DATA) != len(KEYS) * PAGE_SIZE:
    raise RuntimeError('EGI-Vorlagendatei ist beschädigt')
