from rest_framework import serializers
from . import models as m


def serializer(model, fields):
    return type(
        model.__name__ + "Serializer",
        (serializers.ModelSerializer,),
        {
            "Meta": type(
                "Meta",
                (),
                {
                    "model": model,
                    "fields": ["id", "created_at"] + fields,
                    "read_only_fields": ["id", "created_at"],
                },
            )
        },
    )


CollectionSerializer = serializer(
    m.Collection, ["title", "season", "description", "archived"]
)
CapsuleSerializer = serializer(m.Capsule, ["collection", "title"])
LookSerializer = serializer(m.Look, ["capsule", "title"])
TaxonSerializer = serializer(m.Taxon, ["kind", "name", "parent", "active"])
FieldSerializer = serializer(
    m.FieldDefinition, ["key", "label", "type", "options", "required", "active"]
)
RoleSerializer = serializer(m.Role, ["name", "permissions", "collection"])
AssignmentSerializer = serializer(m.Assignment, ["member", "role"])
ItemSerializer = serializer(
    m.Item,
    [
        "collection",
        "author",
        "code",
        "title",
        "category",
        "data",
        "state",
        "version",
        "approved_revision",
        "clearance",
        "embargo_until",
        "merged_into",
    ],
)
ItemSerializer.Meta.read_only_fields += ["author"]
InstanceSerializer = serializer(
    m.Instance,
    ["item", "inventory_no", "size", "location", "condition", "status", "version"],
)


class InventoryInstanceSerializer(InstanceSerializer):
    collection = serializers.UUIDField(source="item.collection_id", read_only=True)
    item_title = serializers.CharField(source="item.title", read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True, allow_null=True)
    condition_name = serializers.CharField(source="condition.name", read_only=True, allow_null=True)
    model_ready = serializers.SerializerMethodField()

    class Meta(InstanceSerializer.Meta):
        fields = InstanceSerializer.Meta.fields + [
            "collection", "item_title", "location_name", "condition_name", "model_ready",
        ]

    def get_model_ready(self, instance):
        return bool(instance.item.approved_revision and instance.item.state != "archived")


class CommentInput(serializers.Serializer):
    text = serializers.CharField(max_length=3000, trim_whitespace=True)
    parent = serializers.UUIDField(required=False, allow_null=True)


LookItemSerializer = serializer(m.LookItem, ["look", "item", "position"])
