"""Pinned official npm archives for an offline Vite / Vitest fixture. No package scripts."""
import io
import tarfile
from pathlib import PurePosixPath


PACKAGES={
    "vite":("8.4.6","b1z0zEJbkB03Zew5iB1JBhEDjfukt/W8pSMyfe+nkXt6H5Etws8QMNrupnu2+sbvy8zwHmW7He47DrYXSgpdAw=="),
    "vitest":("5.1.2","VIa2wXV208WraXUbzH+dQUrGcFpPuaiRA8HlhXS8R6/sy9cynw6OMqGj8fmAlH1hot7huTCtWUE14+FdXU3eLw=="),
    "postcss":("8.5.35","BcO2AITrmcLMT9E6ePMePF2b8zIO3bDQrwcojnCZFncJ0V5cdITS09TOST7mj1wm/lCCMPmwkYUX3kY5zdLifA=="),
    "rolldown":("1.6.0","H0C5vEUKNnSf+RE2ZAx4VHMOX8taWVXwTaQTXVvluKxJyew/IBeyK+WzAIobk4CkV7RGkxb43SVnggpsk4O3MQ=="),
    "picomatch":("4.0.7","qcJu88Q2IWqJsDD529JKMdwGm/dvInW4HvQnRwiH9JtihJvzGOscDtHE3x1pBKeUOTysQ8kVmLnJ2kJu7yhcGA=="),
    "tinyglobby":("0.2.17","wXR/dYpcqKmfWpEdZjiKJOwCNFndD0DMnrW/cYjVGttEkBfVgcLFHoNrlj47mjOVic9yyNu65alsgF4NQyTa2g=="),
    "lightningcss":("1.33.0","WkUDrojuJs0xkgGf2udWxa3yGBRxPtxUkB79i6aCZLRgc7PM8fZe9TosfPDcvEpQZbuFASnHYmRLBLUbmLOIIA=="),
    "chai":("6.3.0","XWAtwJ6OHO+tj0EKCs0Y2UamnyOxseZWltU4x2U2wh8g4AigdjwvtUjvLP2tqkA/avxHEtzxNaqGq/YGNwckKg=="),
    "obug":("3.0.0","5vvB5+W7ePv+p3uqxi+RcW1XAzLW0/hxt3/4X4Lc4qHudzOhmBiBwOY6DRob4WnanAEGvNcLjF+KNOufrUoEQw=="),
    "std-env":("4.3.0","OtU/EgQ1kIm5KwqQpBC6ZEMXrZRui11w8zgfTWp8cdO9B8OaPsbA8bTHO2P+HNo1VlUTGMVBwPhydu6poeXiag=="),
    "tinyexec":("1.3.1","GCvB3aoys96IuDFBMcTB46JOR6mdMtAToqwiW8JlWhsoh1mhHi/xn9ss/Dg7N555GiJyEt2qzoG/NHCwM6h1EA=="),
    "tinybench":("6.2.3","Al01C2JIBnO2CXCAPbpAl6sUiOZHeThGtHYNTa51JRw9PyWOCdr+9Ong05R4qg/Sk3+H645E8ov1h2c58ityNw=="),
    "@types/chai":("5.2.2","8kB30R7Hwqf40JPiKhVzodJs2Qc1ZJ5zuT3uzw5Hq/dhNCl3G3l83jfpdI1e20BP348+fV7VIL/+FxaXkqBmWg=="),
    "expect-type":("1.4.0","KfYbmpRm0VbLjEvVa9yGwCi9GI34xvi7A/HXYWQO65CSD2u3MczUJSuwXKFIxlGsgBQizV9q5J9NHj4VG0n+pA=="),
    "magic-string":("1.4.5","oLLC2+YvQUfAa+vxoufE/yc1icb87M9iXIRqAoR/2EhE/8cb3SF/+Gi0c2By1B+5Vz2e2vQtUvHiu1+63Znh+w=="),
    "@vitest/mocker":("5.1.2","UGc97wUIy0Ji2+9GxzHEJiOhiwkaukgE7VYcUNnjpX3sWnwQ8XogmNXX4WyOukxYgKb8Nh2XFa7KId0ZjpmVhQ=="),
    "es-module-lexer":("2.3.2","poHGpORABojJJucnV9KbOavETW8lBVnphkW77ER5/BQ5Fz7oXSoCNek7IH3vR5nRjdsEz926ibFYX8KtLQmdyw=="),
    "why-is-node-running":("3.2.1","Tb2FUhB4vUsGQlfSquQLYkApkuPAFQXGFzxWKHHumVz2dK+X1RUm/HnID4+TfIGYJ1kTcwOaCk/buYCEJr6YjQ=="),
    "nanoid":("3.3.20","uKdg2G3GNCKQn9byYOpxbGqrT2fGO5KRt5J/8b3pok8rT6qxGWF6hxMyJiEYtAf+FVyYuD9hRaDqX5uPFYJ4ZQ=="),
    "picocolors":("1.1.1","xceH2snhtb5M9liqDsmEw56le376mTZkEX/jEb/RxNFyegNul7eNslCXP9FDj/Lcu0X8KEyMceP2ntpaHrDEVA=="),
    "source-map-js":("1.3.0","pdUVfIWcK0kCgK831ibqkZDcL7I9zljjOu0TQFnA+fiQ6y1CYqYB7RkTOHHO45FGMg5P/Mvk/+4ToQ7gAYAL5Q=="),
    "@oxc-project/types":("0.165.1","u0KG+S/5poBpghyPpUabtuANE9DF0xrT60h5ouR2t9GwCHNz6JjBkrlO+/nzTuAlsMJlUysMBsWO3gGcyHGQyg=="),
    "@rolldown/pluginutils":("1.0.0","aKs/3GSWyV0mrhNmt/96/Z3yczC3yvrzYATCiCXQebBsGyYzjNdUphRVLeJQ67ySKVXRfMxt2lm12pmXvbPFQQ=="),
    "@rolldown/binding-win32-x64-msvc":("1.6.0","LQWydeQypYkdXkFeOVqhzvqajAsiVGaUdwOSa4lojwYv17SNCpelIPhLeTiZt3suqe8SEk1toilbAw77g3pRAw=="),
    "fdir":("6.5.0","tIbYtZbucOs0BRGqPJkshJUYdL+SDH7dVM8gjy+ERp3WAUjLEFJE+02kanyHtwjWOnwrKYBiwAmM0p4kLJAnXg=="),
    "detect-libc":("2.0.3","bwy0MGW55bG41VqxxypOsdSdGqLwXPI/focwgTYCFMbdUiBAxLg9CFzG08sz2aqzknwiX7Hkl0bQENjg8iLByw=="),
    "lightningcss-win32-x64-msvc":("1.33.0","OlEICDx/Xl0FqSp4bry8zFnCvGpig3Gl4gCquvYwHuqJKEC1+n9NgDniFvqHGmMv1ZkqDJrDqKKSykTDX+ehuA=="),
    "@types/deep-eql":("4.0.2","c9h9dVVMigMPc4bwTvC5dxqtqJZwQPePsWjPlpSOnojbor6pGqdk541lfA7AqFQr5pB1BRdq0juY9db81BwyFw=="),
    "@jridgewell/sourcemap-codec":("1.6.0","T7jf+5zgsZHwNJ4lvQ7/aezbyk0nNX+zJVWpmHA7VYsEx7a7qr5Rg5IbtJFqkgze5Y2sruq1RUY8Q837Od7iFw=="),
    "@vitest/spy":("5.1.2","PQl0/3+p9GaY71+MHywN6oyHfLhVDD5kcbm7oNRldA2F0ExMU3S8RQdnpteJ9gFAdK5P6KCgE6LqCpUgy57KzA=="),
    "estree-walker":("3.0.3","7RUKfXgSMMkzt6ZuXmqapOurLGPPfgj6l9uRZ7lRGolvk0y2yocc35LdcxKC5PQZdn2DMqioAQ2NoWcrTKmm6g=="),
    "@jridgewell/trace-mapping":("0.3.31","zzNR+SdQSDJzc8joaeP8QQoCQr8NuYx2dIIytl1QeBEZHJ9uW6hebsrYgbz8hJwUQao3TWCMtmfV8Nu1twOLAw=="),
    "@types/estree":("1.0.0","WulqXMDUTYAXCjZnk6JtIHPigp55cVtDgDrO2gHRwhyJto21+1zbVCtOYB2L1F9w4qCQ0rOGWBnBe0FNTiEJIQ=="),
    "@jridgewell/resolve-uri":("3.1.0","F2msla3tad+Mfht5cJq7LSXcdudKTWCVYUgw6pLFOOHSTtZlj6SWNYAp+AhuqLmWdBO2X5hPrLcu8cVP8fy28w=="),
}


def vite(root):
    from .compat_samples import check,archive
    check(root)
    for pkg,(version,_) in PACKAGES.items():
        name=pkg.split("/")[-1]+"-"+version+".tgz"
        with tarfile.open(fileobj=io.BytesIO(archive(name)),mode="r:gz") as t:
            for entry in t:
                path=PurePosixPath(entry.name)
                if not entry.isfile() or not path.parts or path.parts[0]!="package":continue
                if ".." in path.parts or set("\\\\:")&set(entry.name) or entry.size>100*1024**2:
                    raise ValueError("Unexpected npm sample path or size")
                target=(root/"node_modules"/pkg).joinpath(*path.parts[1:])
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open("xb") as f:f.write(t.extractfile(entry).read())
