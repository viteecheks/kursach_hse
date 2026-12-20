"""Build the structural schema from the fixed ai01 field contract."""
from pipeline import METHODS, VERSION, save, v1


def obj(**props):
    return dict(type="object",properties=props,required=list(props),additionalProperties=False)


def array(item):
    return dict(type="array",items=item)


def schema():
    text=dict(type="string")
    integer=dict(type="integer",minimum=1)
    methods=lambda item:obj(**{m:item for m in METHODS})
    fields={}
    for k,s in v1.read("schema")["properties"].items():
        fields[k]=obj(state=dict(enum=["agree","review","conflict","unrecognized"]),
                      reasons=array(text),methods=methods(s))
    row=obj(page=integer,row=integer,box=dict(type="array",items=dict(type="number"),
            minItems=4,maxItems=4),layer=text,vision=text,proposed=text,
            origin=dict(enum=["layer","vision","both","none"]),errors=array(text),
            confidence=dict(type=["number","null"],minimum=0,maximum=1),
            labels=methods(dict(enum=v1.LABELS)))
    return {"$schema":"https://json-schema.org/draft/2020-12/schema",
            **obj(schema={"const":VERSION},id=text,synthetic={"const":True},
                  review_required={"const":True},publishable={"const":False},
                  source=obj(sha256=dict(type="string",pattern="^[a-f0-9]{64}$"),
                             file=text,pages=integer,ocr=text,parser=text),
                  rows=dict(**array(row),minItems=1),fields=obj(**fields),
                  errors=array(obj(method=dict(enum=list(METHODS)),line=integer,reason=text)))}


if __name__=="__main__":
    save("review.schema",schema())
